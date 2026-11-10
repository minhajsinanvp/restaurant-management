"""MeelMate Print for Windows (1.1.0): tray icon + Printers window. See print-agent.md § Windows app.

Glue only, like ``mac_app``. The shared, tested logic: ``app_support.Fleet`` (one agent child per
printer), ``app_api.PrintersApi`` (every window action) and ``menu_summary`` (tray text);
``win_support`` (paths, Run key, mutex, Job Object). Threads:

- main: pywebview (``webview.start``) with the Printers window, hidden until opened;
- tray: pystray's message loop;
- worker: every second polls the printer agents and refreshes the tray; config changes from the
  window are queued here, so only this thread starts / stops agent children.

What each printer prints is read-only here (Superadmin sets it).
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time

from meelmate_print import win_support as ws
from meelmate_print.app_api import PrintersApi, menu_summary
from meelmate_print.app_support import Fleet, has_token
from meelmate_print.config import AGENT_VERSION, has_printers_list, read_raw, with_printers_list, write_raw

TONE_RGB = {
    "online": (31, 157, 85),
    "offline": (214, 140, 0),
    "error": (207, 58, 58),
    "idle": (140, 140, 140),
    "paused": (140, 140, 140),
}
TONE_MARK = {"online": "●", "offline": "⚠", "error": "⚠", "paused": "⏸", "idle": "○"}
TEST_WAIT_SECONDS = 30
NOTIFY_EVERY_SECONDS = 300
MB_YESNO, MB_ICONQUESTION, MB_ICONINFO, IDYES = 0x4, 0x20, 0x40, 6


def _log(msg: str) -> None:
    print(f"[app {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _cb(fn, *args):
    """A pystray action: it must take (icon, item) exactly, so no default-argument lambdas."""
    return lambda icon, item: fn(*args)


def _noop(icon, item):
    return None


def message_box(text: str, title: str = ws.APP_NAME, flags: int = MB_ICONINFO) -> int:
    try:
        return ctypes.windll.user32.MessageBoxW(0, text, title, flags | 0x40000)  # MB_TOPMOST
    except Exception:
        return 0


def tray_image(tone: str):
    """A printer with a status dot (green / amber / red / grey), drawn at 64 px."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((16, 6, 48, 22), fill=(245, 245, 245), outline=(60, 60, 60), width=3)  # paper in
    d.rounded_rectangle((6, 20, 58, 44), radius=6, fill=(60, 60, 60))  # body
    d.rectangle((16, 38, 48, 58), fill=(245, 245, 245), outline=(60, 60, 60), width=3)  # paper out
    d.line((22, 46, 42, 46), fill=(150, 150, 150), width=2)
    d.line((22, 51, 38, 51), fill=(150, 150, 150), width=2)
    d.ellipse((40, 2, 62, 24), fill=TONE_RGB.get(tone, TONE_RGB["idle"]), outline=(255, 255, 255), width=3)
    return img


class Bridge:
    """pywebview ``js_api``: the page calls ``window.pywebview.api.call(method, params)``."""

    def __init__(self, app: "WinApp"):
        self._app = app

    def call(self, method, params=None):
        if method == "hello":
            _log(f"printers window ready: {(params or {}).get('drawn', 0)} printer(s) drawn")
        return self._app.api.call(str(method), params or {})


class WinApp:
    def __init__(self):
        self.cfg_path = ws.config_path()
        self.executable = sys.executable
        self.job = ws.JobObject()
        self.fleet = Fleet(
            lambda printer_id: ws.agent_command(
                "--run", "--config", str(self.cfg_path), "--printer", printer_id,
                "--status-file", str(self.fleet.status_file(printer_id)), "--app-name", "win",
            ),
            status_dir=ws.status_dir(),
            log_dir=ws.logs_dir(),
            popen=ws.popen_factory(self.job),
            cwd=str(ws.package_root()),
        )
        self.tasks: queue.Queue = queue.Queue()
        self.api = PrintersApi(
            self.cfg_path,
            fleet=self.fleet,
            run_helper=self.run_helper,
            on_change=lambda: self.tasks.put("sync"),
            on_connected=self.enable_login_item,
            open_log=self.open_log,
            platform="windows",
            work_dir=ws.support_dir(),
        )
        self.state: dict = {}
        self.summary: dict = {}
        self.icon = None
        self.window = None
        self.quitting = False
        self.stopping = threading.Event()
        self.pending_tests: dict[str, tuple] = {}
        self.notified: dict[str, float] = {}
        self.last_tones: dict[str, str] = {}
        self.notified_checks: dict[str, str] = {}
        self.started = time.monotonic()

    # --- helpers --------------------------------------------------------------------------

    def run_helper(self, *args: str, timeout: float = 90) -> tuple[int, str]:
        try:
            proc = subprocess.run(
                ws.agent_command(*args), capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout, cwd=str(ws.package_root()),
                creationflags=ws.CREATE_NO_WINDOW, check=False,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
        except subprocess.TimeoutExpired:
            return 124, "The printer did not answer in time."
        return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()

    def enable_login_item(self) -> None:
        """After Connect: start with Windows (the tray's Start with Windows can turn it off)."""
        if not ws.is_frozen() or ws.test_home() is not None:
            return
        try:
            ws.set_login_item(True, self.executable)
        except OSError as exc:
            _log(f"start with Windows: {exc}")

    def open_log(self) -> None:
        folder = ws.logs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))  # noqa: S606 — Explorer on our own log folder

    # --- worker thread: agents + tray -------------------------------------------------------

    def sync(self) -> None:
        raw = read_raw(self.cfg_path)
        if has_token(raw):
            self.fleet.sync(raw)
        else:
            self.fleet.stop_all()

    def worker(self) -> None:
        self.sync()
        while not self.stopping.is_set():
            try:
                task = self.tasks.get(timeout=1.0)
            except queue.Empty:
                task = None
            try:
                if task == "sync":
                    self.sync()
                self.fleet.poll()
                self.refresh()
            except Exception as exc:  # never let the tray stop updating
                _log(f"worker: {exc}")
        self.fleet.stop_all()

    def refresh(self) -> None:
        res = self.api.call("state")
        if not res.get("ok"):
            return
        self.state = res["data"]
        summary = menu_summary(self.state)
        if self.icon is not None:
            if summary.get("tone") != self.summary.get("tone"):
                self.icon.icon = tray_image(summary.get("tone") or "idle")
            self.icon.title = (summary.get("tooltip") or ws.APP_NAME)[:127]
            if json.dumps(summary, sort_keys=True) != json.dumps(self.summary, sort_keys=True):
                self.summary = summary
                self.icon.update_menu()
        self.summary = summary
        self.check_tests()
        self.notify_changes()
        self.notify_self_checks()

    def notify(self, title: str, text: str) -> None:
        if self.icon is not None:
            try:
                self.icon.notify(text, title)
            except Exception:
                pass

    def notify_changes(self) -> None:
        """A Windows notification when a printer goes off (at most every 5 min per printer)."""
        now = time.monotonic()
        for card in self.state.get("printers") or []:
            tone = (card.get("status") or {}).get("tone") or "idle"
            before = self.last_tones.get(card["id"])
            self.last_tones[card["id"]] = tone
            if now - self.started < 30 or before != "online" or tone not in ("offline", "error"):
                continue
            if now - self.notified.get(card["id"], -1e9) < NOTIFY_EVERY_SECONDS:
                continue
            self.notified[card["id"]] = now
            status = card.get("status") or {}
            self.notify(f"{card['name']}: {status.get('label')}", status.get("detail") or "Check the printer.")

    def card(self, printer_id: str) -> dict:
        return next((c for c in self.state.get("printers") or [] if c["id"] == printer_id), {})

    def check_tests(self) -> None:
        for printer_id, (before, deadline) in list(self.pending_tests.items()):
            card = self.card(printer_id)
            test = card.get("last_test") or {}
            name = card.get("name") or "The printer"
            if test.get("at") and test.get("at") != before:
                del self.pending_tests[printer_id]
                if test.get("ok"):
                    self.notify("Test page sent", f"{name}: check the paper (MEELMATE … TEST OK).")
                else:
                    self.notify("Printer not ready", f"{name}: {test.get('error') or 'did not print'}")
            elif time.monotonic() > deadline:
                del self.pending_tests[printer_id]
                self.notify("Printer not ready", f"{name} did not answer. Check it is on and connected.")

    # --- tray ------------------------------------------------------------------------------

    def menu_items(self):
        import pystray

        item, menu = pystray.MenuItem, pystray.Menu
        s = self.summary or {}
        items = [
            item(f"{ws.APP_NAME} {AGENT_VERSION}", _noop, enabled=False),
            item(s.get("connection") or "Starting…", _noop, enabled=False),
            menu.SEPARATOR,
        ]
        printers = s.get("printers") or []
        if not printers and s.get("tone") != "error":
            items.append(item("No printer added yet", _noop, enabled=False))
        for p in printers:
            pid = p["id"]
            sub = [item(p["status"], _noop, enabled=False)]
            if p.get("paper"):  # 1.2.6: "Paper low · about 4 bills left" / "Paper out"
                sub.append(item(f"⚠  {p['paper']}", _noop, enabled=False))
            if p.get("detail"):
                sub.append(item(p["detail"], _noop, enabled=False))
            if p.get("last"):
                sub.append(item(p["last"], _noop, enabled=False))
            busy = pid in self.pending_tests
            sub += [
                menu.SEPARATOR,
                item("Printing test page…" if busy else "Print test page", _cb(self.test_page, pid),
                     enabled=not busy),
                item("New roll fitted", _cb(self.new_roll, pid)),
                *([item("Reprint last bill", _cb(self.reprint_last, pid))] if p.get("can_reprint") else []),
                item("Pause" if p["enabled"] else "Resume",
                     _cb(self.pause if p["enabled"] else self.resume, pid)),
                item("Printer settings…", _cb(self.open_window, "")),
            ]
            items.append(item(f"{TONE_MARK.get(p['tone'], '○')}  {p['title']}", menu(*sub)))
        if s.get("self_check_warning"):
            items.append(item(f"⚠  {s['self_check_warning']}", _cb(self.open_window, "")))
        if s.get("paper_warning"):
            items.append(item(f"⚠  {s['paper_warning']}", _cb(self.open_window, "")))
        if s.get("warning"):
            items.append(item(f"⚠  {s['warning']}", _cb(self.open_window, "")))
        can_login = ws.is_frozen() and ws.test_home() is None
        items += [
            menu.SEPARATOR,
            item("Printers…", _cb(self.open_window, ""), default=True),
            item("Add printer…", _cb(self.open_window, "add")),
            item("Connect to MeelMate…", _cb(self.open_window, "connect")),
            menu.SEPARATOR,
            item("Start with Windows", _cb(self.toggle_login), enabled=can_login,
                 checked=lambda it: can_login and ws.login_item_enabled(self.executable)),
            item("Open log folder", _cb(self.open_log)),
            item(f"Quit {ws.APP_NAME}", _cb(self.quit)),
        ]
        return items

    def start_tray(self) -> None:
        import pystray

        self.icon = pystray.Icon(
            "MeelMatePrint", tray_image("idle"), ws.APP_NAME, menu=pystray.Menu(lambda: self.menu_items())
        )
        self.icon.run()

    # --- actions ---------------------------------------------------------------------------

    def test_page(self, printer_id: str) -> None:
        before = (self.card(printer_id).get("last_test") or {}).get("at")
        res = self.api.call("test_page", {"id": printer_id})
        if not res.get("ok"):
            self.notify("Printer not ready", res.get("error") or "The test page could not be sent.")
        elif res["data"].get("queued"):
            self.pending_tests[printer_id] = (before, time.monotonic() + TEST_WAIT_SECONDS)
        else:
            self.notify("Test page sent", "Check the paper: it should say MEELMATE … TEST OK.")

    def reprint_last(self, printer_id: str) -> None:
        res = self.api.call("reprint_last", {"id": printer_id})
        if not res.get("ok"):
            self.notify("Could not reprint", res.get("error") or "Try again.")
        else:
            self.notify("Reprinting the last bill", "It prints with REPRINT on top.")

    def notify_self_checks(self) -> None:
        """1.2.7: a Windows notification when a morning self-check finds a problem (once each)."""
        for p in (self.summary or {}).get("printers") or []:
            at = p.get("self_check_at")
            if not at or self.notified_checks.get(p["id"]) == at:
                continue
            self.notified_checks[p["id"]] = at
            self.notify(p["title"].split(" — ")[0], p["self_check"])

    def new_roll(self, printer_id: str) -> None:
        name = self.card(printer_id).get("name") or "the printer"
        if message_box(f"Fitted a new paper roll in {name}?", flags=MB_YESNO | MB_ICONQUESTION) != IDYES:
            return
        res = self.api.call("new_roll", {"id": printer_id})
        if res.get("ok"):
            self.notify("New roll noted", f"{name}: the paper count starts again.")
        else:
            self.notify("Could not save the new roll", res.get("error") or "Try again.")

    def pause(self, printer_id: str) -> None:
        card = self.card(printer_id)
        real = [x for x in card.get("prints") or [] if not x.startswith("Everything")]
        if real and message_box(
            f"{card.get('name')} prints {', '.join(real)}. While it is paused those slips fail "
            "(Retry them in MeelMate when it is back).\n\nPause it?",
            flags=MB_YESNO | MB_ICONQUESTION,
        ) != IDYES:
            return
        self.api.call("pause", {"id": printer_id})

    def resume(self, printer_id: str) -> None:
        self.api.call("resume", {"id": printer_id})

    def toggle_login(self) -> None:
        try:
            ws.set_login_item(not ws.login_item_enabled(self.executable), self.executable)
        except OSError as exc:
            message_box(f"Could not change Start with Windows: {exc}")

    def open_window(self, mode: str) -> None:
        if self.window is None:
            return
        self.window.show()
        try:
            self.window.restore()
        except Exception:
            pass
        if mode:
            self.window.evaluate_js(f"window.mmOpen && window.mmOpen({json.dumps(mode)})")

    def on_closing(self):
        """Closing the window hides it; the app keeps printing from the tray."""
        if self.quitting:
            return True
        threading.Thread(target=self.window.hide, daemon=True).start()
        return False

    def quit(self) -> None:
        self.quitting = True
        self.stopping.set()
        self.fleet.stop_all()
        if self.icon is not None:
            self.icon.stop()
        if self.window is not None:
            self.window.destroy()

    # --- start -----------------------------------------------------------------------------

    def run(self) -> None:
        import webview

        raw = read_raw(self.cfg_path)
        if raw and not has_printers_list(raw):
            write_raw(self.cfg_path, with_printers_list(raw))
            _log("config moved to the printers list")
        if ws.remove_legacy_task():
            _log("removed the old MeelMate Print scheduled task")
        connected = has_token(raw)
        start_mode = os.environ.get("MEELMATE_PRINT_OPEN", "").replace("printers", "") or (
            "" if connected else "connect"
        )
        show = bool(start_mode) or not connected or "MEELMATE_PRINT_OPEN" in os.environ
        url = ws.page_path().as_uri() + (f"#{start_mode}" if start_mode else "")
        self.window = webview.create_window(
            f"{ws.APP_NAME} — Printers", url, js_api=Bridge(self), width=860, height=700,
            min_size=(520, 420), hidden=not show,
        )
        self.window.events.closing += self.on_closing
        threading.Thread(target=self.start_tray, daemon=True).start()
        threading.Thread(target=self.worker, daemon=True).start()
        # 1.2.6: no sleep while the app runs (a sleeping counter PC prints nothing). Main
        # thread: the request lasts as long as the thread that made it.
        _log("keep awake: on" if ws.keep_awake() else "keep awake: not available")
        webview.start()  # returns when the window is destroyed (Quit)
        self.stopping.set()
        self.fleet.stop_all()


def main() -> None:
    ws.logs_dir().mkdir(parents=True, exist_ok=True)
    log = ws.log_path()
    ws.rotate_log(log)
    if ws.is_frozen():  # a windowed exe has no console
        stream = open(log, "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = stream
    if ws.single_instance() is None:
        message_box(
            f"{ws.APP_NAME} is already running.\n\nLook for the printer icon next to the clock "
            "(click ^ if it is hidden)."
        )
        return
    _log(f"{ws.APP_NAME} {AGENT_VERSION} starting (pid {os.getpid()})")
    WinApp().run()
