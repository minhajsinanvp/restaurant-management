"""Windows smoke test for MeelMate Print: the upgrade path a live shop takes, on a real Windows
machine (GitHub windows-latest), with a pretend MeelMate API and a pretend network printer
(smoke_server.py). Run by .github/workflows/print-app-windows-smoke.yml:

    python smoke_test.py --old-setup <1.2.5 setup.exe> --new-setup <new setup.exe> --out <dir>

Each check prints one ``[PASS]`` / ``[FAIL]`` line (``[INFO]`` = noted, not judged); exit code 1
when any check failed. Real USB can't be tested here: the printer is the network kind (TCP 9100).
Needs psutil. Installs into the runner user's %LOCALAPPDATA% (do not run on a shop PC).
"""
from __future__ import annotations

import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import traceback
import winreg
from pathlib import Path

import psutil

HERE = Path(__file__).resolve().parent
CORE = HERE.parent.parent / "core"
sys.path.insert(0, str(HERE))
import smoke_server  # noqa: E402

APP_NAME = "MeelMate Print"
EXE_NAME = "MeelMatePrint.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
LOCAL = Path(os.environ["LOCALAPPDATA"])
APP_DIR = LOCAL / "Programs" / APP_NAME
EXE = APP_DIR / EXE_NAME
SUPPORT = LOCAL / APP_NAME
# The version being tested = this checkout's AGENT_VERSION (the new version, 1.2.8, ...).
NEW = re.search(r'AGENT_VERSION = "([^"]+)"', (CORE / "meelmate_print" / "config.py").read_text()).group(1)
CONFIG = SUPPORT / "config.yaml"
STATUS = SUPPORT / "status" / "counter.json"
AGENT_ID = "cashier-pc"
TOKEN = "smoke-" + secrets.token_hex(12)

RESULTS: list[tuple[str, str, str]] = []
T0 = time.time()


def say(msg: str) -> None:
    print(f"[{time.time() - T0:7.1f}s] {msg}", flush=True)


def check(name: str, ok: bool, evidence: str) -> bool:
    tag = "PASS" if ok else "FAIL"
    RESULTS.append((tag, name, evidence))
    print(f"[{tag}] {name} - {evidence}", flush=True)
    return ok


def info(name: str, evidence: str) -> None:
    RESULTS.append(("INFO", name, evidence))
    print(f"[INFO] {name} - {evidence}", flush=True)


def wait_for(fn, timeout: float, every: float = 0.5):
    end = time.time() + timeout
    while True:
        try:
            value = fn()
        except Exception:
            value = None
        if value:
            return value
        if time.time() >= end:
            return None
        time.sleep(every)


# --- processes ---------------------------------------------------------------------------


def app_procs() -> list[psutil.Process]:
    out = []
    for p in psutil.process_iter(["name", "cmdline"]):
        if (p.info.get("name") or "").lower() == EXE_NAME.lower():
            out.append(p)
    return out


def is_agent(p: psutil.Process) -> bool:
    try:
        return "--run" in (p.cmdline() or [])
    except psutil.Error:
        return False


def tray_pids() -> list[int]:
    return [p.pid for p in app_procs() if not is_agent(p)]


def agent_pids() -> list[int]:
    return [p.pid for p in app_procs() if is_agent(p)]


def kill_all() -> None:
    for p in app_procs():
        try:
            p.kill()
        except psutil.Error:
            pass


def describe_procs() -> str:
    rows = []
    for p in app_procs():
        try:
            rows.append(f"{p.pid}:{'agent' if is_agent(p) else 'tray'}:{p.status()}")
        except psutil.Error:
            pass
    return ", ".join(rows) or "none"


# --- Windows bits --------------------------------------------------------------------------


def run_key() -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return str(winreg.QueryValueEx(key, APP_NAME)[0])
    except OSError:
        return None


def set_run_key(exe: Path) -> None:
    """What 1.2.5 wrote after Connect (win_support.set_login_item)."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{exe}"')


def launch_like_logon() -> str:
    """Start the app the way Windows does at sign-in: the Run key's command."""
    cmd = run_key() or f'"{EXE}"'
    exe = cmd.strip().strip('"')
    os.startfile(exe)  # noqa: S606 - ShellExecute, like Explorer
    return cmd


def install(setup: Path, log: Path) -> int:
    proc = subprocess.run(
        [str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", f"/LOG={log}"],
        timeout=600, check=False,
    )
    return proc.returncode


def write_config() -> str:
    """A connected 1.2.5 counter: one printer on this computer's agent id. Mazak's is USB; the
    runner has no USB printer, so this one is the network kind on the pretend printer."""
    text = (
        "# MeelMate Print config - written by the app (never share: holds the shop token)\n"
        "api_base: http://127.0.0.1:8765/api/v1\n"
        f"token: {TOKEN}\n"
        f"agent_id: {AGENT_ID}\n"
        "heartbeat_seconds: 10\n"
        "printers:\n"
        "- id: counter\n"
        "  name: Counter printer\n"
        f"  agent_id: {AGENT_ID}\n"
        "  transport: network\n"
        "  network:\n"
        "    host: 127.0.0.1\n"
        "    port: 9100\n"
        "  paper: 80\n"
    )
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(text, encoding="utf-8")
    return text


# --- pretend server helpers ----------------------------------------------------------------


class Smoke:
    def __init__(self, world: smoke_server.World, printer: smoke_server.Printer):
        self.world = world
        self.printer = printer

    def heartbeat_since(self, since: float, *, version: str | None = None, status: str | None = None):
        for hb in reversed(self.world.snapshot()["heartbeats"]):
            if hb["at"] < since:
                break
            if version and hb.get("agent_version") != version:
                continue
            if status and hb.get("printer_status") != status:
                continue
            return hb
        return None

    def queue(self, fixture: str = "bill_token", *, repeat_lines: int = 1, label: str = "") -> tuple[str, str]:
        job = self.world.add_job(fixture, repeat_lines=repeat_lines, label=label)
        return job["id"], job["payload"].get("invoice_number") or job["payload"].get("number") or ""

    def job(self, job_id: str) -> dict:
        return self.world.snapshot()["jobs"][job_id]

    def wait_done(self, job_id: str, timeout: float) -> tuple[str, float, dict]:
        start = time.time()
        found = wait_for(lambda: self.job(job_id)["status"] in ("printed", "failed") and self.job(job_id), timeout)
        job = found or self.job(job_id)
        return job["status"], time.time() - start, job

    def slip_for(self, number: str):
        for slip in self.world.snapshot()["prints"]:
            if number in slip["numbers"]:
                return slip
        return None

    def print_bill(self, name: str, *, timeout: float = 30, fixture: str = "bill_token") -> bool:
        job_id, number = self.queue(fixture, label=name)
        status, took, job = self.wait_done(job_id, timeout)
        slip = wait_for(lambda: self.slip_for(number), 5)
        printed_ack = next((a for a in job["acks"] if a.get("status") == "printed"), None)
        mm = (printed_ack or {}).get("paper_used_mm")
        return check(
            name,
            status == "printed" and slip is not None,
            f"bill {number}: ack {status} after {took:.1f} s; printer got "
            + (f"{slip['bytes']} bytes ({slip['file']})" if slip else "nothing")
            + (f"; paper_used_mm={mm}" if mm else "")
            + (f"; error: {job['error_message']}" if job.get("error_message") else ""),
        )

    def wait_online(self, since: float, timeout: float = 30):
        return wait_for(lambda: self.heartbeat_since(since, status="online"), timeout)


# --- the test -------------------------------------------------------------------------------


def run(args, smoke: Smoke, out: Path) -> None:
    kill_all()

    # 1. 1.2.5 as the shop has it now
    rc = install(Path(args.old_setup), out / "install-1.2.5.log")
    check("Install 1.2.5 silently", rc == 0 and EXE.exists(), f"setup exit {rc}, {EXE} {'exists' if EXE.exists() else 'MISSING'}")
    config_before = write_config()
    set_run_key(EXE)
    t = time.time()
    launch_like_logon()
    hb = wait_for(lambda: smoke.heartbeat_since(t, version="1.2.5"), 120)
    check("1.2.5 runs and reaches MeelMate", bool(hb),
          f"heartbeat agent_id={hb.get('agent_id')} version={hb.get('agent_version')} printer={hb.get('printer_status')} "
          f"after {hb['at'] - t:.0f} s; processes {describe_procs()}" if hb else f"no 1.2.5 heartbeat in 120 s; processes {describe_procs()}")
    if hb:
        smoke.wait_online(t, 30)
        smoke.print_bill("1.2.5 prints a bill (before the upgrade)")

    # 2. upgrade over the running 1.2.5
    old_pids = [p.pid for p in app_procs()]
    rc = install(Path(args.new_setup), out / f"install-{NEW}.log")
    gone = wait_for(lambda: not any(psutil.pid_exists(pid) for pid in old_pids), 20)
    check(f"Upgrade to {NEW} silently over the running 1.2.5", rc == 0 and EXE.exists() and bool(gone),
          f"setup exit {rc}; old processes {old_pids} {'stopped' if gone else 'STILL RUNNING'}")
    time.sleep(8)
    running = app_procs()
    info("App running right after a silent upgrade?",
         ("yes: " + describe_procs()) if running else
         "no - the installer starts the app only from its last page ('Open MeelMate Print', ticked), "
         "which a silent install skips; a double-click install with that box left ticked starts it")
    config_after = CONFIG.read_text(encoding="utf-8") if CONFIG.exists() else ""
    check("Config kept by the upgrade (token, agent id, printer)", config_after == config_before,
          "config.yaml unchanged byte for byte" if config_after == config_before else "config.yaml CHANGED")
    rk = run_key()
    check("Start with Windows kept", rk is not None and rk.strip('"').lower() == str(EXE).lower(),
          f"HKCU Run 'MeelMate Print' = {rk}")

    # 3. the new version starts the way it would at the next sign-in, if the box was unticked
    t = time.time()
    if not running:
        launch_like_logon()
    hb = wait_for(lambda: smoke.heartbeat_since(t, version=NEW), 120)
    check(f"{NEW} runs and reaches MeelMate with the same agent id + token", bool(hb) and hb.get("agent_id") == AGENT_ID,
          f"heartbeat agent_id={hb.get('agent_id')} version={hb.get('agent_version')} transport={hb.get('transport')} "
          f"printer={hb.get('printer_status')} after {hb['at'] - t:.0f} s; processes {describe_procs()}"
          if hb else f"no {NEW} heartbeat in 120 s; processes {describe_procs()}")
    if not hb:
        return
    seen = smoke.world.snapshot()
    unknown = seen["unknown"]
    check(f"{NEW} only calls endpoints the server has", not unknown,
          f"calls {seen['requests_seen']}" + (f"; UNKNOWN {unknown}" if unknown else ""))
    smoke.wait_online(t, 30)
    smoke.print_bill(f"{NEW} prints a bill and acks it printed")
    if tuple(int(x) for x in NEW.split(".")) >= (1, 2, 8):  # expense vouchers (expenses.md § Voucher); the real server only sends them to 1.2.8+
        smoke.print_bill(f"{NEW} prints an expense voucher", fixture="expense_voucher")

    # 4. printer switched off, then back
    smoke.printer.set_mode("off")
    job_id, number = smoke.queue(label="printer off")
    status, took, job = smoke.wait_done(job_id, 40)
    check("Printer off: the bill fails quickly (not stuck)", status == "failed" and took <= 30,
          f"bill {number}: ack {status} after {took:.1f} s; error: {job.get('error_message')[:140]}")
    t = time.time()
    smoke.printer.set_mode("normal")
    hb = smoke.wait_online(t, 30)
    check("Printer back on: shows online again", bool(hb),
          f"online heartbeat {hb['at'] - t:.1f} s after the printer came back" if hb else "no online heartbeat in 30 s")
    smoke.print_bill("Printer back on: the next bill prints")

    # 5. stuck printer: takes the connection, never reads a byte
    agent_before = agent_pids()
    smoke.printer.set_mode("stall")
    t = time.time()
    job_id, number = smoke.queue(repeat_lines=20000, label="stuck printer, long bill")
    status, took, job = smoke.wait_done(job_id, 120)
    check("Stuck printer: the bill fails within the time limit (no freeze)", status == "failed" and took <= 60,
          f"bill {number} (very long, 3.5 MB, more than the network buffers hold): ack {status} after {took:.1f} s; error: {(job.get('error_message') or '')[:140]}")
    after = time.time()
    hb = wait_for(lambda: smoke.heartbeat_since(after), 30)
    polled = wait_for(lambda: any(p["at"] > after for p in smoke.world.snapshot()["polls"]), 15)
    check("Stuck printer: the app keeps polling and heartbeating", bool(hb) and bool(polled),
          f"heartbeat {'yes' if hb else 'NO'}, poll {'yes' if polled else 'NO'} after the failed bill; processes {describe_procs()}")
    job_id, number = smoke.queue(label="stuck printer, normal bill")
    status, took, job = smoke.wait_done(job_id, 60)
    info("Stuck printer, normal-size bill",
         f"bill {number}: ack {status} after {took:.1f} s"
         + (f"; error: {job.get('error_message')[:120]}" if job.get("error_message") else "")
         + " (a short slip fits in the network buffers, so a printer that takes the connection "
           "but never reads looks printed to any network sender)")
    t = time.time()
    smoke.printer.set_mode("normal")
    smoke.wait_online(t, 30)
    ok = smoke.print_bill("Stuck printer cleared: the next bill prints (no PC restart)")
    same = agent_pids() == agent_before
    check("Stuck printer: no app restart was needed", same,
          f"printer agent pid {agent_before} -> {agent_pids()}")

    # 6a. printer agent killed hard -> the app starts a new one
    pids = agent_pids()
    t = time.time()
    for pid in pids:
        psutil.Process(pid).kill()
    new = wait_for(lambda: [p for p in agent_pids() if p not in pids], 60)
    check("Printer agent killed hard: the app starts a new one", bool(new) and time.time() - t <= 30,
          f"killed {pids}, new agent {new} after {time.time() - t:.1f} s (stated: 2-5 s backoff)" if new
          else f"killed {pids}, no new agent in 60 s; processes {describe_procs()}")
    hb = wait_for(lambda: smoke.heartbeat_since(t, version=NEW), 60)
    smoke.wait_online(t, 30)
    smoke.print_bill("After the kill: the next bill prints")
    log = wait_for(lambda: next((x for x in smoke.world.snapshot()["logs"] if x["reason"] == "crash" and x["at"] > t), None), 90)
    check("After the kill: the app uploads its log (reason crash)", bool(log) and not log["has_cr"],
          f"log upload {log['bytes']} bytes, version {log['agent_version']}, plain line endings={not log['has_cr']} ({log['file']})"
          if log else "no crash log upload in 90 s")

    # 6b. printer agent hangs (process frozen, can't answer) -> killed after 90 s, new one starts
    pids = agent_pids()
    t = time.time()
    for pid in pids:
        psutil.Process(pid).suspend()
    say(f"suspended printer agent {pids}; the app should notice in ~90 s")
    new = wait_for(lambda: [p for p in agent_pids() if p not in pids], 200, every=1)
    took = time.time() - t
    old_gone = wait_for(lambda: not any(psutil.pid_exists(p) for p in pids), 20)
    check("Printer agent frozen: the app kills it and starts a new one", bool(new) and took <= 130,
          (f"froze {pids}, new agent {new} after {took:.0f} s (stated: status older than 90 s); "
           f"frozen one {'ended' if old_gone else 'STILL THERE'}") if new
          else f"froze {pids}, no new agent in 200 s; processes {describe_procs()}")
    if not new:
        for pid in pids:
            try:
                psutil.Process(pid).resume()
            except psutil.Error:
                pass
    smoke.wait_online(t, 60)
    smoke.print_bill("After the freeze: the next bill prints")
    log = wait_for(lambda: next((x for x in smoke.world.snapshot()["logs"]
                                 if x["reason"] == "restarted_after_freeze" and x["at"] > t), None), 90)
    check("After the freeze: the app uploads its log (reason restarted_after_freeze)", bool(log),
          f"log upload {log['bytes']} bytes, version {log['agent_version']} ({log['file']})" if log
          else "no restarted_after_freeze log upload in 90 s")
    info("Agent that will not die even after kill (stuck in a kernel USB call)",
         "can't be made on a runner without a USB printer; covered by unit tests "
         "test_logship (kill that times out still starts a new child, stop never raises)")

    # 6c. the whole app killed hard -> its agents go with it; next sign-in brings it back
    trays = tray_pids()
    agents = agent_pids()
    for pid in trays:
        psutil.Process(pid).kill()
    gone = wait_for(lambda: not any(psutil.pid_exists(p) for p in agents), 15)
    check("App killed hard: its printer agent stops too (nothing left holding the printer)", bool(gone),
          f"killed app {trays}; agent {agents} {'ended' if gone else 'STILL RUNNING'}; processes {describe_procs()}")
    info("App killed hard: who starts it again?",
         "nothing until the next sign-in / PC start (Run key) or a click on the icon; there is no "
         "outside watchdog for the app itself, only for its printer agents")
    t = time.time()
    launch_like_logon()
    hb = wait_for(lambda: smoke.heartbeat_since(t, version=NEW), 120)
    check("App started again (as at sign-in): back to MeelMate", bool(hb),
          f"heartbeat after {hb['at'] - t:.0f} s" if hb else f"no heartbeat in 120 s; processes {describe_procs()}")
    smoke.wait_online(t, 30)
    smoke.print_bill("After the app restart: the next bill prints")

    config_end = CONFIG.read_text(encoding="utf-8") if CONFIG.exists() else ""
    check("Config still intact after all of it", TOKEN in config_end and f"agent_id: {AGENT_ID}" in config_end,
          "token and agent_id cashier-pc still in config.yaml" if TOKEN in config_end else "token / agent_id LOST")

    # 7. revert plan: put 1.2.5 back over the running the new version (what we do at the shop if the new version misbehaves)
    old_pids = [p.pid for p in app_procs()]
    rc = install(Path(args.old_setup), out / "rollback-1.2.5.log")
    gone = wait_for(lambda: not any(psutil.pid_exists(pid) for pid in old_pids), 20)
    check(f"Rollback: 1.2.5 installs over the running {NEW}", rc == 0 and EXE.exists() and bool(gone),
          f"setup exit {rc}; {NEW} processes {old_pids} {'stopped' if gone else 'STILL RUNNING'}")
    config_rb = CONFIG.read_text(encoding="utf-8") if CONFIG.exists() else ""
    check("Rollback: token, agent id and printer kept", TOKEN in config_rb and f"agent_id: {AGENT_ID}" in config_rb,
          "token and agent_id cashier-pc still in config.yaml" if TOKEN in config_rb else "token / agent_id LOST")
    time.sleep(5)
    t = time.time()
    if not app_procs():
        launch_like_logon()
    hb = wait_for(lambda: smoke.heartbeat_since(t, version="1.2.5"), 120)
    check("Rollback: 1.2.5 runs again and reaches MeelMate", bool(hb) and hb.get("agent_id") == AGENT_ID,
          f"heartbeat version={hb.get('agent_version')} agent_id={hb.get('agent_id')} after {hb['at'] - t:.0f} s"
          if hb else f"no 1.2.5 heartbeat in 120 s; processes {describe_procs()}")
    if hb:
        smoke.wait_online(t, 30)
        smoke.print_bill("Rollback: 1.2.5 prints a bill again")


def unit_tests(out: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "-v", "test_windows", "test_extras", "test_logship"],
        cwd=str(CORE / "tests"), capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=600, check=False,
    )
    text = (proc.stdout or "") + (proc.stderr or "")
    (out / "unit-tests-windows.txt").write_text(text, encoding="utf-8")
    ran = re.search(r"Ran (\d+) tests?", text)
    key = [name for name in ("test_stuck_write_is_cancelled_within_the_time_limit",
                             "test_first_chunk_timeout_with_zero_bytes_is_nothing_sent",
                             "test_kill_that_times_out_still_starts_a_new_child",
                             "test_stop_never_raises_on_a_stuck_child")
           if re.search(rf"{name} .*\.\.\. ok", text)]
    check("Unit tests on Windows (FakeKernel32 stuck USB write / CancelIoEx, zombie child)",
          proc.returncode == 0 and len(key) == 4,
          f"{ran.group(1) if ran else '?'} tests, exit {proc.returncode}; key tests ok: {len(key)}/4")


def uninstall(out: Path) -> None:
    unins = sorted(APP_DIR.glob("unins*.exe"))
    if not unins:
        check("Uninstall", False, f"no uninstaller in {APP_DIR}")
        return
    kill_all()  # like the user quitting the app from its icon first
    subprocess.run([str(unins[-1]), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                    f"/LOG={out / 'uninstall.log'}"], timeout=300, check=False)
    gone = wait_for(lambda: not EXE.exists(), 90)
    procs = describe_procs()
    rk = run_key()
    check("Uninstall removes the app, its processes and Start with Windows",
          bool(gone) and procs == "none" and rk is None,
          f"exe {'gone' if gone else 'STILL THERE'}; processes {procs}; Run key {rk!r}; "
          f"settings folder kept={CONFIG.exists()} (by design)")


def collect(out: Path) -> None:
    dest = out / "app-data"
    for sub in ("logs", "status"):
        src = SUPPORT / sub
        if src.exists():
            shutil.copytree(src, dest / sub, dirs_exist_ok=True)
    if CONFIG.exists():
        (dest / "config.yaml").write_text(CONFIG.read_text(encoding="utf-8").replace(TOKEN, "<token>"), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--old-setup", required=True)
    parser.add_argument("--new-setup", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--skip-unit-tests", action="store_true")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    world, printer, _httpd = smoke_server.start(token=TOKEN, out_dir=out / "pretend",
                                                fixtures=CORE / "tests" / "fixtures")
    smoke = Smoke(world, printer)
    say(f"pretend API on :8765, pretend printer on :9100, app dir {APP_DIR}")
    try:
        run(args, smoke, out)
    except Exception:
        traceback.print_exc()
        check("Smoke test ran to the end", False, "driver error (see traceback above)")
    finally:
        collect(out)
    try:
        uninstall(out)
    except Exception:
        traceback.print_exc()
        check("Uninstall", False, "driver error")
    kill_all()
    if not args.skip_unit_tests:
        unit_tests(out)

    lines = ["", "==== MeelMate Print Windows smoke test ===="]
    lines += [f"[{tag}] {name} - {ev}" for tag, name, ev in RESULTS]
    failed = [r for r in RESULTS if r[0] == "FAIL"]
    lines.append(f"==== {len(failed)} failed, {sum(r[0] == 'PASS' for r in RESULTS)} passed ====")
    lines.append("Not tested here: a real USB printer (no USB printer on the runner; the stuck-USB "
                 "fix is covered by the FakeKernel32 unit tests).")
    text = "\n".join(lines)
    print(text, flush=True)
    (out / "summary.txt").write_text(text + "\n", encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("```\n" + text + "\n```\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
