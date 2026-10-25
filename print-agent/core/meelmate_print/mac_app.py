"""MeelMate Print — macOS menu-bar app (agent 0.6.0). See print-agent.md § Mac app.

AppKit glue only: the logic (paths, config edits, menu text, supervisor, login item) is
in ``mac_support`` and tested there. The app never touches Bluetooth itself; the agent
and the ``--list-bluetooth`` / ``--test-page`` helpers run as children, so a Bluetooth
crash never takes the menu down, and macOS asks for Bluetooth once, for this app.
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import threading
import time

import objc
from AppKit import (
    NSAlert,
    NSAlertFirstButtonReturn,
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
    NSPopUpButton,
    NSSecureTextField,
    NSStatusBar,
    NSTextField,
    NSVariableStatusItemLength,
    NSView,
    NSWorkspace,
)
from Foundation import NSURL, NSMakeRect, NSObject, NSRunLoop, NSRunLoopCommonModes, NSTimer
from PyObjCTools import AppHelper

from meelmate_print import mac_support as ms
from meelmate_print.app_support import Fleet
from meelmate_print.config import (
    AGENT_VERSION,
    ConfigError,
    enabled_printers,
    has_printers_list,
    printer_name,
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
}


def _log(msg: str) -> None:
    print(f"[app {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _run_helper(*args: str, timeout: float = 90) -> tuple[int, str]:
    """One-shot child (``--list-bluetooth``, ``--test-page``): exit code + output."""
    try:
        proc = subprocess.run(
            ms.agent_command(*args), capture_output=True, text=True, timeout=timeout,
            cwd=str(ms.package_root()), check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, "The printer did not answer in time."
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()


def _in_background(work, done) -> None:
    """Run ``work()`` on a thread, then ``done(result)`` on the main thread."""

    def runner():
        try:
            result = work()
        except Exception as exc:  # surfaced in the UI, never kills the app
            result = exc
        AppHelper.callAfter(done, result)

    threading.Thread(target=runner, daemon=True).start()


class AppController(NSObject):
    def init(self):
        self = objc.super(AppController, self).init()
        if self is None:
            return None
        self.cfg_path = ms.config_path()
        self.bundle = ms.bundle_path() if ms.is_frozen() else None
        self.executable = sys.executable
        # 0.10.0: one agent child per printer (print-agent.md § Several printers).
        self.fleet = Fleet(
            lambda printer_id: ms.agent_command(
                "--run", "--config", str(self.cfg_path), "--printer", printer_id,
                "--status-file", str(self.fleet.status_file(printer_id)), "--app-name", "mac",
            ),
            status_dir=ms.status_dir(),
            log_dir=ms.logs_dir(),
            cwd=str(ms.package_root()),
        )
        self.bt_devices: list[dict] = []
        self.bt_error = ""
        self.busy = ""
        return self

    # --- lifecycle ----------------------------------------------------------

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
            self.refresh_printers()
        else:
            AppHelper.callAfter(self.first_run)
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
    def first_entry(self) -> dict | None:
        return ms.first_printer(read_raw(self.cfg_path))

    @objc.python_method
    def seed_config(self):
        if self.cfg_path.exists():
            return
        seed = ms.seed_config_path()
        if seed is not None:
            write_raw(self.cfg_path, read_raw(seed))
            _log(f"config seeded from {seed}")

    # --- menus --------------------------------------------------------------

    @objc.python_method
    def build_edit_menu(self):
        # Menu-bar apps have no visible menu, but Cmd+V in the token field needs an Edit menu.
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
    def _item(self, title, action=None, enabled=True):
        item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
        if action:
            item.setTarget_(self)
        item.setEnabled_(enabled)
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

        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        self.title_item = self._item(f"{ms.APP_NAME} {AGENT_VERSION}", enabled=False)
        self.conn_item = self._item("Starting…", enabled=False)
        self.printer_item = self._item("", enabled=False)
        self.last_item = self._item("", enabled=False)
        for item in (self.title_item, self.conn_item, self.printer_item, self.last_item):
            menu.addItem_(item)
        menu.addItem_(NSMenuItem.separatorItem())
        self.test_item = self._item("Print test page", "testPage:")
        menu.addItem_(self.test_item)
        self.printers_item = self._item("Printer")
        self.printers_menu = NSMenu.alloc().init()
        self.printers_menu.setAutoenablesItems_(False)
        self.printers_item.setSubmenu_(self.printers_menu)
        menu.addItem_(self.printers_item)
        menu.addItem_(self._item("Connect to MeelMate…", "connect:"))
        menu.addItem_(NSMenuItem.separatorItem())
        self.login_item = self._item("Open at login", "toggleLogin:")
        menu.addItem_(self.login_item)
        menu.addItem_(self._item("Show log", "showLog:"))
        menu.addItem_(self._item(f"Quit {ms.APP_NAME}", "quit:"))
        self.status_item.setMenu_(menu)
        self.rebuild_printers_menu()

    @objc.python_method
    def rebuild_printers_menu(self):
        menu = self.printers_menu
        menu.removeAllItems()
        kind, current = ms.printer_choice(self.first_entry() or {})
        menu.addItem_(self._item("Bluetooth printers", enabled=False))
        if self.busy == "bluetooth":
            menu.addItem_(self._item("  Looking for paired printers…", enabled=False))
        elif self.bt_error:
            menu.addItem_(self._item(f"  {self.bt_error[:60]}", enabled=False))
        elif not self.bt_devices:
            menu.addItem_(self._item("  No paired Bluetooth devices", enabled=False))
        for dev in self.bt_devices:
            label = dev["name"] + ("" if dev.get("is_printer") else "  (not a printer?)")
            item = self._item(f"  {label}", "chooseBluetooth:")
            item.setRepresentedObject_(dev["address"])
            item.setToolTip_(dev["address"])
            item.setState_(ON if kind == "bluetooth" and current == dev["address"] else OFF)
            menu.addItem_(item)
        menu.addItem_(self._item("  Pair a new printer in Bluetooth settings…", "openBluetooth:"))
        menu.addItem_(NSMenuItem.separatorItem())
        usb = self._item("USB printer", "chooseUsb:")
        usb.setState_(ON if kind == "usb" else OFF)
        menu.addItem_(usb)
        net = self._item("Network printer (WiFi / LAN)…", "chooseNetwork:")
        net.setState_(ON if kind == "network" else OFF)
        if kind == "network":
            net.setToolTip_(current)
        menu.addItem_(net)
        menu.addItem_(NSMenuItem.separatorItem())
        menu.addItem_(self._item("Refresh list", "refreshPrinters:"))

    # --- timer: status → menu ----------------------------------------------

    @objc.python_method
    def read_status(self, printer_id: str) -> dict | None:
        try:
            return json.loads(self.fleet.status_file(printer_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    @objc.python_method
    def printer_view(self, printer_id: str, configured: bool) -> dict:
        sup = self.fleet.supervisors.get(printer_id)
        running = bool(sup and sup.running)
        status = self.read_status(printer_id) if running else None
        if status and status.get("pid") != self.fleet.pid(printer_id):
            status = None  # left over from the previous agent
        return ms.menu_view(
            status,
            configured=configured,
            agent_running=running,
            restart_in=sup.restart_in() if sup else None,
            agent_error=sup.last_error if sup else "",
        )

    def tick_(self, _timer):
        self.fleet.poll()
        raw = read_raw(self.cfg_path)
        configured = ms.has_token(raw)
        printers = enabled_printers(raw) if configured and has_printers_list(raw) else []
        views = [(p, self.printer_view(p["id"], configured)) for p in printers]
        if views:
            view = dict(views[0][1])
            view["tone"] = ms.worst_tone([v["tone"] for _, v in views])
            if len(views) > 1:
                lines = [f"{printer_name(p)}: {v['printer'] or v['connection']}" for p, v in views]
                view["printer"] = f"{view['printer']}  (+{len(views) - 1} more printers)"
                view["printer_tip"] = "\n".join(lines)
                view["tooltip"] = f"{ms.APP_NAME}: " + " · ".join(lines)
        elif configured:
            view = {
                "tone": "offline", "connection": "Connected to MeelMate", "connection_tip": "",
                "printer": "No printer added yet — use Printer ▸", "printer_tip": "", "last": "",
                "tooltip": f"{ms.APP_NAME}: no printer added yet",
            }
        else:
            view = ms.menu_view(None, configured=False, agent_running=False)
        if self.busy == "test":
            view = {**view, "tone": "idle", "connection": "Printing test page…"}
        self.conn_item.setTitle_(view["connection"])
        self.conn_item.setToolTip_(view.get("connection_tip") or None)
        self.printer_item.setTitle_(view["printer"])
        self.printer_item.setHidden_(not view["printer"])
        self.printer_item.setToolTip_(view.get("printer_tip") or None)
        self.last_item.setTitle_(view["last"])
        self.last_item.setHidden_(not view["last"])
        self.test_item.setEnabled_(configured and not self.busy)
        self.printers_item.setEnabled_(not self.busy or self.busy == "bluetooth")
        can_login = self.bundle is not None and ms.test_home() is None
        self.login_item.setEnabled_(can_login)
        self.login_item.setState_(
            ON if can_login and ms.login_item_enabled(self.executable) else OFF
        )
        self.set_tone(view["tone"], view["tooltip"])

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

    # --- dialogs -------------------------------------------------------------

    @objc.python_method
    def alert(self, title: str, text: str, buttons=("OK",)) -> int:
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        alert = NSAlert.alloc().init()
        alert.setMessageText_(title)
        alert.setInformativeText_(text)
        for label in buttons:
            alert.addButtonWithTitle_(label)
        return alert.runModal() - NSAlertFirstButtonReturn  # 0 = first button

    @objc.python_method
    def _fields_view(self, rows):
        width, row_h = 380, 50
        view = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, width, row_h * len(rows)))
        y = row_h * len(rows)
        for label_text, field in rows:
            y -= 18
            label = NSTextField.labelWithString_(label_text)
            label.setFrame_(NSMakeRect(0, y, width, 16))
            label.setFont_(NSFont.systemFontOfSize_(11))
            y -= 26
            field.setFrame_(NSMakeRect(0, y, width, 24))
            view.addSubview_(label)
            view.addSubview_(field)
            y -= 6
        return view

    @objc.python_method
    def first_run(self):
        if self.alert(
            f"Welcome to {ms.APP_NAME}",
            "This Mac will print MeelMate KOTs and bills on your thermal printer.\n\n"
            "1. Connect this Mac to your shop (you need the shop print token from "
            "MeelMate Superadmin → Printer).\n2. Choose your Bluetooth printer.\n3. Print a test page.",
            ("Connect", "Later"),
        ) == 0:
            self.connect_dialog()

    @objc.python_method
    def connect_dialog(self, values: dict | None = None):
        raw = read_raw(self.cfg_path)
        seed = read_raw(ms.seed_config_path()) if ms.seed_config_path() else {}
        values = values or {
            "api_base": raw.get("api_base") or seed.get("api_base") or ms.DEFAULT_API_BASE,
            "token": "",
            "agent_id": raw.get("agent_id") or ms.default_agent_id(),
        }
        server = NSTextField.alloc().init()
        server.setStringValue_(values["api_base"])
        token = NSSecureTextField.alloc().init()
        token.setStringValue_(values.get("token") or "")
        if ms.has_token(raw):
            token.setPlaceholderString_("Leave empty to keep the current token")
        else:
            token.setPlaceholderString_("Paste the shop print token")
        name = NSTextField.alloc().init()
        name.setStringValue_(values["agent_id"])
        name.setPlaceholderString_("e.g. counter-mac")

        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Connect to MeelMate")
        alert.setInformativeText_(
            "Paste the shop print token from MeelMate Superadmin → Printer. "
            "The name tells this Mac apart in Admin → Printer."
        )
        alert.setAccessoryView_(self._fields_view((
            ("MeelMate server", server),
            ("Shop print token", token),
            ("This Mac's name in MeelMate", name),
        )))
        alert.addButtonWithTitle_("Connect")
        alert.addButtonWithTitle_("Cancel")
        alert.window().setInitialFirstResponder_(token)
        if alert.runModal() != NSAlertFirstButtonReturn:
            return
        entered = {
            "api_base": str(server.stringValue()).strip() or ms.DEFAULT_API_BASE,
            "token": str(token.stringValue()).strip() or str(raw.get("token") or ""),
            "agent_id": ms.clean_agent_id(str(name.stringValue())) or ms.default_agent_id(),
        }
        if not entered["token"]:
            self.alert("Token needed", "Paste the shop print token from MeelMate Superadmin → Printer.")
            self.connect_dialog({**entered, "token": ""})
            return
        self.busy = "connect"
        self.conn_item.setTitle_("Connecting…")
        _in_background(
            lambda: ms.check_connection(
                entered["api_base"], entered["token"], entered["agent_id"], version=AGENT_VERSION
            ),
            lambda result: self.connect_done(entered, result),
        )

    @objc.python_method
    def connect_done(self, entered: dict, result):
        self.busy = ""
        if isinstance(result, Exception):
            self.alert("Could not connect", str(result))
            self.connect_dialog(entered)  # keep server + token: usually only one is wrong
            return
        raw = with_printers_list(ms.set_connection(read_raw(self.cfg_path), **entered))
        write_raw(self.cfg_path, raw)
        _log(f"connected agent_id={raw['agent_id']} shop={result.get('slug')}")
        if self.bundle is not None and ms.test_home() is None:
            try:
                ms.set_login_item(True, self.executable)
            except OSError as exc:
                _log(f"login item: {exc}")
        self.sync_printers()  # a new token / server restarts every printer
        shop = result.get("name") or "your shop"
        if ms.first_printer(raw) is None:
            self.alert(
                f"Connected to {shop}",
                "MeelMate can see this Mac now (Admin → Printer shows it live).\n\n"
                "Next: choose your printer. Pair it in Bluetooth settings first if it is new "
                "(PIN is often 1234 or 0000).",
                ("Choose printer",),
            )
            self.choose_printer_wizard()
        else:
            self.alert(f"Connected to {shop}", "Printing will continue on the same printer.")

    @objc.python_method
    def choose_printer_wizard(self):
        self.busy = "bluetooth"
        self.rebuild_printers_menu()
        _in_background(self._list_bluetooth, self._wizard_list_done)

    @objc.python_method
    def _wizard_list_done(self, result):
        self._bluetooth_done(result)
        devices = list(self.bt_devices)
        popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(0, 0, 380, 26), False)
        choices: list[tuple[str, str]] = []
        for dev in devices:
            popup.addItemWithTitle_(f"{dev['name']}  ({dev['address']})")
            choices.append(("bluetooth", dev["address"]))
        popup.addItemWithTitle_("USB printer (cable)")
        choices.append(("usb", ""))
        popup.addItemWithTitle_("Network printer (WiFi / LAN)…")
        choices.append(("network", ""))
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Choose your printer")
        hint = (
            "Bluetooth printers paired with this Mac are listed first."
            if devices else
            (self.bt_error or "No paired Bluetooth printer found.")
            + "\n\nPair it in System Settings → Bluetooth, then use Printer ▸ Refresh list."
        )
        alert.setInformativeText_(hint)
        alert.setAccessoryView_(popup)
        alert.addButtonWithTitle_("Use this printer")
        alert.addButtonWithTitle_("Later")
        if alert.runModal() != NSAlertFirstButtonReturn:
            return
        kind, address = choices[int(popup.indexOfSelectedItem())]
        if kind == "bluetooth":
            self.use_bluetooth(address)
        elif kind == "usb":
            self.chooseUsb_(None)
        else:
            self.chooseNetwork_(None)

    # --- printers ------------------------------------------------------------

    @objc.python_method
    def _list_bluetooth(self):
        code, out = _run_helper("--list-bluetooth", timeout=60)
        if code != 0:
            raise RuntimeError(out.splitlines()[-1] if out else f"exit {code}")
        line = [ln for ln in out.splitlines() if ln.strip().startswith("[")]
        return json.loads(line[-1]) if line else []

    @objc.python_method
    def refresh_printers(self):
        kind, _ = ms.printer_choice(self.first_entry() or {})
        if kind not in ("bluetooth", "none") and not self.bt_devices:
            return  # USB / network shop: don't ask for Bluetooth until they open the list
        self.busy = "bluetooth"
        self.rebuild_printers_menu()
        _in_background(self._list_bluetooth, self._bluetooth_done)

    @objc.python_method
    def _bluetooth_done(self, result):
        self.busy = ""
        if isinstance(result, Exception):
            self.bt_devices = []
            self.bt_error = (
                "Allow Bluetooth for MeelMate Print (Privacy & Security)"
                if "permission" in str(result).lower() or "134" in str(result)
                else str(result)
            )
        else:
            self.bt_devices = result
            self.bt_error = ""
        self.rebuild_printers_menu()

    def refreshPrinters_(self, _sender):
        self.busy = "bluetooth"
        self.rebuild_printers_menu()
        _in_background(self._list_bluetooth, self._bluetooth_done)

    def openBluetooth_(self, _sender):
        ms.open_settings("bluetooth")

    def chooseBluetooth_(self, sender):
        self.use_bluetooth(str(sender.representedObject()))

    @objc.python_method
    def use_bluetooth(self, address: str):
        dev = next((d for d in self.bt_devices if d["address"] == address), None)
        name = dev["name"] if dev else address
        choice = ms.set_bluetooth_printer(self.first_entry() or {}, address=address, name=name)
        self.save_printer(choice, name)

    def chooseUsb_(self, _sender):
        self.save_printer(ms.set_usb_printer(self.first_entry() or {}), "USB printer")

    def chooseNetwork_(self, _sender):
        entry = self.first_entry() or {}
        _, current = ms.printer_choice(entry)
        field = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, 380, 24))
        field.setStringValue_(current if entry.get("transport") == "network" else "")
        field.setPlaceholderString_("192.168.1.50 (port 9100) or 192.168.1.50:9100")
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Network printer")
        alert.setInformativeText_("The printer's IP address on the shop WiFi / LAN (see its self-test slip).")
        alert.setAccessoryView_(field)
        alert.addButtonWithTitle_("Use this printer")
        alert.addButtonWithTitle_("Cancel")
        alert.window().setInitialFirstResponder_(field)
        if alert.runModal() != NSAlertFirstButtonReturn:
            return
        try:
            host, port = ms.parse_host_port(str(field.stringValue()))
        except ValueError as exc:
            self.alert("Check the address", str(exc))
            return
        choice = ms.set_network_printer(entry, host=host, port=port)
        self.save_printer(choice, "Network printer", detail=f"{host}:{port}")

    @objc.python_method
    def save_printer(self, choice: dict, name: str, detail: str = ""):
        try:
            raw = ms.apply_printer_choice(read_raw(self.cfg_path), choice, name)
        except ConfigError as exc:
            self.alert("Printer already added", str(exc))
            return
        write_raw(self.cfg_path, raw)
        _log(f"printer set: transport={choice.get('transport')} {detail or name}")
        self.rebuild_printers_menu()
        self.sync_printers()
        name = detail or name
        if self.alert(
            f"Printer set: {name}",
            "Print a test page now to check paper and connection?",
            ("Print test page", "Later"),
        ) == 0:
            self.testPage_(None)

    # --- actions -------------------------------------------------------------

    def connect_(self, _sender):
        self.connect_dialog()

    def testPage_(self, _sender):
        if self.busy:
            return
        entry = self.first_entry()
        if entry is None:
            self.alert("No printer yet", "Choose your printer in Printer ▸ first.")
            return
        printer_id = entry["id"]
        self.busy = "test"
        self.fleet.pause(printer_id)  # a USB printer can only be opened by one process
        _in_background(
            # status file: print on the paper Superadmin set (the agent's last one, 0.8.0).
            lambda: _run_helper(
                "--test-page", "--config", str(self.cfg_path), "--printer", printer_id,
                "--status-file", str(self.fleet.status_file(printer_id)), timeout=60,
            ),
            lambda result: self._test_done(printer_id, result),
        )

    @objc.python_method
    def _test_done(self, printer_id: str, result):
        self.busy = ""
        if ms.has_token(read_raw(self.cfg_path)):
            self.fleet.resume(printer_id)
        if isinstance(result, Exception):
            code, out = 1, str(result)
        else:
            code, out = result
        if code == 0:
            self.alert(
                "Test page sent",
                "Check the printer: it should say MEELMATE … TEST OK.\n\n"
                "Paper blank? Flip the paper roll (thermal side faces the print head).",
            )
        else:
            reason = out.splitlines()[-1] if out else f"exit {code}"
            self.alert(
                "Printer not ready",
                f"{reason}\n\nTurn the printer on, keep it near this Mac, and disconnect it "
                "from any phone. Then try Print test page again.",
            )

    def toggleLogin_(self, _sender):
        enabled = ms.login_item_enabled(self.executable)
        try:
            ms.set_login_item(not enabled, self.executable)
        except OSError as exc:
            self.alert("Could not change Open at login", str(exc))
        self.tick_(None)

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
