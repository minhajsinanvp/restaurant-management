"""MeelMate Print — macOS menu-bar app (0.10.x: several printers). See print-agent.md § Mac app
and § Printers window.

AppKit glue only. The logic is shared and tested: ``app_support`` (one agent child per printer,
connect), ``app_api`` (the Printers window's actions + the menu summary), ``mac_support``
(paths, login item). The app never touches a printer itself: each printer's agent and the
``--discover`` / ``--test-page`` helpers run as children, so a Bluetooth crash never takes the
menu down, and macOS asks for Bluetooth once, for this app.

What each printer prints is read-only here (Superadmin sets it).
"""
from __future__ import annotations

import fcntl
import os
import subprocess
import sys
import time

import objc
from AppKit import (
    NSAlert,
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSAttributedString,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSForegroundColorAttributeName,
    NSImage,
    NSImageLeft,
    NSMenu,
    NSMenuItem,
    NSMutableAttributedString,
    NSStatusBar,
    NSVariableStatusItemLength,
    NSWorkspace,
)
from Foundation import NSURL, NSObject, NSRunLoop, NSRunLoopCommonModes, NSTimer
from PyObjCTools import AppHelper

from meelmate_print import mac_support as ms
from meelmate_print.app_api import PrintersApi, menu_summary
from meelmate_print.app_support import Fleet
from meelmate_print.config import (
    AGENT_VERSION,
    has_printers_list,
    read_raw,
    with_printers_list,
    write_raw,
)

ON, OFF = 1, 0  # NSControlStateValueOn / Off

TONE_COLORS = {
    "online": NSColor.systemGreenColor,
    "offline": NSColor.systemOrangeColor,
    "error": NSColor.systemRedColor,
    "idle": NSColor.secondaryLabelColor,
    "paused": NSColor.tertiaryLabelColor,
}
TEST_WAIT_SECONDS = 30  # a queued test page that nobody printed by then is reported failed


def _log(msg: str) -> None:
    print(f"[app {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _run_helper(*args: str, timeout: float = 90) -> tuple[int, str]:
    """One-shot child (``--discover``, ``--test-page``): exit code + output."""
    try:
        proc = subprocess.run(
            ms.agent_command(*args), capture_output=True, text=True, timeout=timeout,
            cwd=str(ms.package_root()), check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, "The printer did not answer in time."
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()


class AppController(NSObject):
    def init(self):
        self = objc.super(AppController, self).init()
        if self is None:
            return None
        self.cfg_path = ms.config_path()
        self.bundle = ms.bundle_path() if ms.is_frozen() else None
        self.executable = sys.executable
        # One agent child per printer (print-agent.md § Several printers).
        self.fleet = Fleet(
            lambda printer_id: ms.agent_command(
                "--run", "--config", str(self.cfg_path), "--printer", printer_id,
                "--status-file", str(self.fleet.status_file(printer_id)), "--app-name", "mac",
            ),
            status_dir=ms.status_dir(),
            log_dir=ms.logs_dir(),
            cwd=str(ms.package_root()),
        )
        self.api = PrintersApi(
            self.cfg_path,
            fleet=self.fleet,
            run_helper=_run_helper,
            on_change=lambda: AppHelper.callAfter(self.sync_printers),
            on_connected=lambda: AppHelper.callAfter(self.enable_login_item),
            open_log=lambda: AppHelper.callAfter(self.showLog_, None),
            platform="mac",
            work_dir=ms.support_dir(),
        )
        self.window = None
        self.summary: dict = {}
        self.pending_tests: dict[str, tuple] = {}  # printer id -> (last_test.at before, deadline)
        return self

    # --- lifecycle ----------------------------------------------------------------------------

    def applicationDidFinishLaunching_(self, _note):
        self.build_edit_menu()
        self.build_status_item()
        self.seed_config()
        if self.bundle is not None and ms.test_home() is None:
            if ms.stop_legacy_agent(self.executable):
                _log("stopped the old MeelMate Print background agent")
        raw = read_raw(self.cfg_path)
        if raw and not has_printers_list(raw):
            # 0.10.0: one printer → printers: [it] (same agent_id: Superadmin keeps its ticks).
            write_raw(self.cfg_path, with_printers_list(raw))
            _log("config moved to the printers list")
        if ms.has_token(raw):
            self.sync_printers()
        else:
            AppHelper.callAfter(self.open_window, "connect")
        if os.environ.get("MEELMATE_PRINT_OPEN"):  # dev / test: open the window at launch
            AppHelper.callAfter(self.open_window, os.environ["MEELMATE_PRINT_OPEN"].replace("printers", ""))
        timer = NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
            1.0, self, "tick:", None, True
        )
        NSRunLoop.currentRunLoop().addTimer_forMode_(timer, NSRunLoopCommonModes)
        self.tick_(None)

    def applicationWillTerminate_(self, _note):
        self.fleet.stop_all()

    @objc.python_method
    def sync_printers(self):
        """Start / stop / restart printer agents to match config.yaml."""
        raw = read_raw(self.cfg_path)
        if ms.has_token(raw):
            self.fleet.sync(raw)
        else:
            self.fleet.stop_all()

    @objc.python_method
    def enable_login_item(self):
        """After Connect: start at login (the menu's Open at login can turn it off again)."""
        if self.bundle is None or ms.test_home() is not None:
            return
        try:
            ms.set_login_item(True, self.executable)
        except OSError as exc:
            _log(f"login item: {exc}")

    @objc.python_method
    def seed_config(self):
        if self.cfg_path.exists():
            return
        seed = ms.seed_config_path()
        if seed is not None:
            write_raw(self.cfg_path, read_raw(seed))
            _log(f"config seeded from {seed}")

    @objc.python_method
    def open_window(self, mode: str = ""):
        if self.window is None:
            from meelmate_print.mac_window import PrintersWindow

            self.window = PrintersWindow(self.api, log=_log)
        self.window.show(mode)

    # --- menus --------------------------------------------------------------------------------

    @objc.python_method
    def build_edit_menu(self):
        # Menu-bar apps have no visible menu, but Cmd+C / Cmd+V in the window need an Edit menu.
        main = NSMenu.alloc().init()
        holder = NSMenuItem.alloc().init()
        main.addItem_(holder)
        edit = NSMenu.alloc().initWithTitle_("Edit")
        for title, action, key in (
            ("Undo", "undo:", "z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"),
            ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a"),
        ):
            edit.addItemWithTitle_action_keyEquivalent_(title, action, key)
        holder.setSubmenu_(edit)
        NSApplication.sharedApplication().setMainMenu_(main)

    @objc.python_method
    def _item(self, title, action=None, enabled=True, represented=None):
        item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
        if action:
            item.setTarget_(self)
        item.setEnabled_(enabled)
        if represented is not None:
            item.setRepresentedObject_(represented)
        return item

    @objc.python_method
    def build_status_item(self):
        self.status_item = NSStatusBar.systemStatusBar().statusItemWithLength_(
            NSVariableStatusItemLength
        )
        button = self.status_item.button()
        image = NSImage.imageWithSystemSymbolName_accessibilityDescription_("printer.fill", ms.APP_NAME)
        if image is not None:
            image.setTemplate_(True)
            button.setImage_(image)
            button.setImagePosition_(NSImageLeft)
        else:
            button.setTitle_("MM")
        self.menu = NSMenu.alloc().init()
        self.menu.setAutoenablesItems_(False)
        self.menu.setDelegate_(self)  # menuNeedsUpdate_: rebuilt each time it opens
        self.status_item.setMenu_(self.menu)
        self.rebuild_menu()

    def menuNeedsUpdate_(self, _menu):
        self.refresh_summary()
        self.rebuild_menu()

    @objc.python_method
    def _dot_title(self, tone: str, text: str):
        title = NSMutableAttributedString.alloc().initWithString_(f"●  {text}")
        color = TONE_COLORS.get(tone, NSColor.secondaryLabelColor)()
        title.addAttribute_value_range_(NSForegroundColorAttributeName, color, (0, 1))
        title.addAttribute_value_range_(NSFontAttributeName, NSFont.menuFontOfSize_(0), (0, len(text) + 3))
        return title

    @objc.python_method
    def rebuild_menu(self):
        menu, s = self.menu, self.summary
        menu.removeAllItems()
        menu.addItem_(self._item(f"{ms.APP_NAME} {AGENT_VERSION}", enabled=False))
        menu.addItem_(self._item(s.get("connection") or "Starting…", enabled=False))
        menu.addItem_(NSMenuItem.separatorItem())
        printers = s.get("printers") or []
        if not printers and s.get("tone") != "error":
            menu.addItem_(self._item("No printer added yet", enabled=False))
        for p in printers:
            item = self._item(p["title"])
            item.setAttributedTitle_(self._dot_title(p["tone"], p["title"]))
            sub = NSMenu.alloc().init()
            sub.setAutoenablesItems_(False)
            sub.addItem_(self._item(p["status"], enabled=False))
            if p.get("paper"):  # 1.2.6
                sub.addItem_(self._item(f"⚠︎  {p['paper']}", enabled=False))
            if p["detail"]:
                sub.addItem_(self._item(p["detail"], enabled=False))
            if p["last"]:
                sub.addItem_(self._item(p["last"], enabled=False))
            sub.addItem_(NSMenuItem.separatorItem())
            busy = p["id"] in self.pending_tests
            sub.addItem_(self._item(
                "Printing test page…" if busy else "Print test page", "testPage:",
                enabled=not busy, represented=p["id"],
            ))
            sub.addItem_(self._item("New roll fitted", "newRoll:", represented=p["id"]))
            if p.get("can_reprint"):  # 1.2.7
                sub.addItem_(self._item("Reprint last bill", "reprintLast:", represented=p["id"]))
            sub.addItem_(self._item(
                "Pause" if p["enabled"] else "Resume",
                "pausePrinter:" if p["enabled"] else "resumePrinter:", represented=p["id"],
            ))
            sub.addItem_(self._item("Printer settings…", "openPrinters:"))
            item.setSubmenu_(sub)
            menu.addItem_(item)
        if s.get("self_check_warning"):  # 1.2.7 morning self-check (menu line, no pop-up)
            menu.addItem_(self._item(f"⚠︎  {s['self_check_warning']}", "openPrinters:"))
        if s.get("paper_warning"):
            menu.addItem_(self._item(f"⚠︎  {s['paper_warning']}", "openPrinters:"))
        if s.get("warning"):
            menu.addItem_(self._item(f"⚠︎  {s['warning']}", "openPrinters:"))
        menu.addItem_(NSMenuItem.separatorItem())
        menu.addItem_(self._item("Printers…", "openPrinters:"))
        menu.addItem_(self._item("Add printer…", "addPrinter:"))
        menu.addItem_(self._item("Connect to MeelMate…", "connect:"))
        menu.addItem_(NSMenuItem.separatorItem())
        can_login = self.bundle is not None and ms.test_home() is None
        login = self._item("Open at login", "toggleLogin:", enabled=can_login)
        login.setState_(ON if can_login and ms.login_item_enabled(self.executable) else OFF)
        menu.addItem_(login)
        menu.addItem_(self._item("Show log", "showLog:"))
        menu.addItem_(self._item(f"Quit {ms.APP_NAME}", "quit:"))

    # --- timer: status → icon ------------------------------------------------------------------

    @objc.python_method
    def refresh_summary(self):
        res = self.api.call("state")
        if res.get("ok"):
            self.state = res["data"]
            self.summary = menu_summary(self.state)

    def tick_(self, _timer):
        self.fleet.poll()
        self.refresh_summary()
        s = self.summary
        self.set_tone(s.get("tone") or "idle", s.get("tooltip") or ms.APP_NAME)
        self.check_tests()

    @objc.python_method
    def set_tone(self, tone: str, tooltip: str):
        color = TONE_COLORS.get(tone, NSColor.secondaryLabelColor)()
        dot = NSAttributedString.alloc().initWithString_attributes_(
            " ●", {NSForegroundColorAttributeName: color, NSFontAttributeName: NSFont.systemFontOfSize_(10)}
        )
        button = self.status_item.button()
        button.setAttributedTitle_(dot)
        button.setToolTip_(tooltip)
        button.setAccessibilityLabel_(tooltip)

    # --- test page from the menu ---------------------------------------------------------------

    @objc.python_method
    def card(self, printer_id: str) -> dict | None:
        for card in (getattr(self, "state", None) or {}).get("printers") or []:
            if card["id"] == printer_id:
                return card
        return None

    def testPage_(self, sender):
        printer_id = str(sender.representedObject())
        card = self.card(printer_id) or {}
        before = (card.get("last_test") or {}).get("at")
        res = self.api.call("test_page", {"id": printer_id})
        if not res.get("ok"):
            self.alert("Printer not ready", res.get("error") or "The test page could not be sent.")
            return
        if res["data"].get("queued"):
            self.pending_tests[printer_id] = (before, time.monotonic() + TEST_WAIT_SECONDS)
        else:
            self.alert("Test page sent", "Check the printer: it should say MEELMATE … TEST OK.")

    @objc.python_method
    def check_tests(self):
        for printer_id, (before, deadline) in list(self.pending_tests.items()):
            card = self.card(printer_id) or {}
            test = card.get("last_test") or {}
            name = card.get("name") or "The printer"
            if test.get("at") and test.get("at") != before:
                del self.pending_tests[printer_id]
                if test.get("ok"):
                    self.alert("Test page sent", f"{name}: check the paper. It should say MEELMATE … TEST OK.\n\n"
                               "Paper blank? Flip the roll (the thermal side faces the print head).")
                else:
                    self.alert("Printer not ready", f"{name}: {test.get('error') or 'did not print'}\n\n"
                               "Turn the printer on, keep it near, and disconnect it from any phone. Then try again.")
            elif time.monotonic() > deadline:
                del self.pending_tests[printer_id]
                self.alert("Printer not ready", f"{name} did not answer. Check it is on and connected.")

    # --- actions -------------------------------------------------------------------------------

    @objc.python_method
    def alert(self, title: str, text: str, buttons=("OK",)) -> int:
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        alert = NSAlert.alloc().init()
        alert.setMessageText_(title)
        alert.setInformativeText_(text)
        for label in buttons:
            alert.addButtonWithTitle_(label)
        return alert.runModal() - 1000  # 0 = first button

    def pausePrinter_(self, sender):
        printer_id = str(sender.representedObject())
        card = self.card(printer_id) or {}
        real = [x for x in (card.get("prints") or []) if not x.startswith("Everything")]
        if real and self.alert(
            f"Pause {card.get('name')}?",
            f"It prints {', '.join(real)}. While it is paused those slips fail (Retry them in "
            "MeelMate when it is back).",
            ("Pause", "Cancel"),
        ) != 0:
            return
        res = self.api.call("pause", {"id": printer_id})
        if not res.get("ok"):
            self.alert("Could not pause", res.get("error") or "")

    def reprintLast_(self, sender):
        res = self.api.call("reprint_last", {"id": str(sender.representedObject())})
        if not res.get("ok"):
            self.alert("Could not reprint", res.get("error") or "")

    def newRoll_(self, sender):
        printer_id = str(sender.representedObject())
        name = (self.card(printer_id) or {}).get("name") or "the printer"
        if self.alert(f"Fitted a new paper roll in {name}?", "The paper count starts again.",
                      ("New roll fitted", "Cancel")) != 0:
            return
        res = self.api.call("new_roll", {"id": printer_id})
        if not res.get("ok"):
            self.alert("Could not save the new roll", res.get("error") or "")

    def resumePrinter_(self, sender):
        res = self.api.call("resume", {"id": str(sender.representedObject())})
        if not res.get("ok"):
            self.alert("Could not resume", res.get("error") or "")

    def openPrinters_(self, _sender):
        self.open_window("")

    def addPrinter_(self, _sender):
        self.open_window("add")

    def connect_(self, _sender):
        self.open_window("connect")

    def toggleLogin_(self, _sender):
        enabled = ms.login_item_enabled(self.executable)
        try:
            ms.set_login_item(not enabled, self.executable)
        except OSError as exc:
            self.alert("Could not change Open at login", str(exc))

    def showLog_(self, _sender):
        # The app log plus one printer-<id>.log per printer.
        folder = ms.logs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(str(folder)))

    def quit_(self, _sender):
        self.fleet.stop_all()
        NSApplication.sharedApplication().terminate_(None)


def _single_instance():
    """Hold the lock for the app's lifetime; None when another copy holds it."""
    path = ms.lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


def _plain_alert(title: str, text: str) -> None:
    NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    alert = NSAlert.alloc().init()
    alert.setMessageText_(title)
    alert.setInformativeText_(text)
    alert.addButtonWithTitle_("OK")
    alert.runModal()


def main() -> None:
    log = ms.log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    ms.rotate_log(log)
    if ms.is_frozen():
        # Launched from Finder / launchd: nowhere else to print.
        stream = open(log, "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = stream

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)

    problem = ms.install_problem(ms.bundle_path() if ms.is_frozen() else None)
    if problem:
        _plain_alert(f"Move {ms.APP_NAME} to Applications", problem)
        return
    lock = _single_instance()
    if lock is None:
        _plain_alert(
            f"{ms.APP_NAME} is already running",
            "Look for the printer icon in the menu bar at the top right of the screen.",
        )
        return

    _log(f"{ms.APP_NAME} {AGENT_VERSION} starting (pid {os.getpid()})")
    controller = AppController.alloc().init()
    app.setDelegate_(controller)
    AppHelper.runEventLoop()
    lock.close()
