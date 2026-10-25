"""Mac printer (CUPS) transport (1.0.0): a printer added in System Settings → Printers & Scanners,
for receipt printers that only work through their Mac driver.

ESC/POS bytes go through the queue untouched (``lp -o raw``). CUPS accepts a job even when the
printer is off, so ``write`` waits until CUPS says the job **completed** before it returns; a
paused queue, a failed job or no finish within ``timeout`` cancels the job (it must never print
late, or twice after a Retry) and raises. See print-agent.md § Mac printer.

The Windows twin is the spooler transport (``transport: windows``, PLAN.md Phase 1).
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import time
from typing import Any, Callable

# English lpstat / lp messages whatever the Mac's language (we parse them).
_ENV = {**os.environ, "LC_ALL": "C", "LANG": "C"}
_RECEIPT_HINT = re.compile(r"pos|receipt|thermal|tm-|tm_|xp-|xp_|rp\d|58|80|esc|hoin|food ?chow|rongta|tvs|epson tm", re.I)


class CupsTransportError(RuntimeError):
    pass


def _default_run(args: list[str], data: bytes | None = None, timeout: float = 15.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            args, input=data, capture_output=True, timeout=timeout, env=_ENV, check=False
        )
    except FileNotFoundError as exc:
        raise CupsTransportError("Printing system (CUPS) not found on this computer") from exc
    except subprocess.TimeoutExpired as exc:
        raise CupsTransportError(f"{args[0]} did not answer") from exc
    out = (proc.stdout or b"") + (proc.stderr or b"")
    return proc.returncode, out.decode("utf-8", "replace")


def queue_state(queue: str, run: Callable = _default_run) -> tuple[bool, str]:
    """(usable, detail) from ``lpstat -p QUEUE``: idle / printing → usable; disabled (paused,
    printer not connected) or missing → not, with CUPS's reason line."""
    code, out = run(["lpstat", "-p", queue])
    lines = [ln for ln in out.splitlines() if ln.strip()]
    head = next((ln for ln in lines if ln.startswith(f"printer {queue} ")), "")
    if code != 0 or not head:
        return False, f"Mac printer {queue!r} not found. Add it in System Settings → Printers & Scanners."
    if " disabled" in head:
        reason = ""
        index = lines.index(head)
        if index + 1 < len(lines) and lines[index + 1][:1].isspace():
            reason = lines[index + 1].strip().rstrip(".")
        return False, f"Mac printer {queue} is paused" + (f": {reason}" if reason else "") + "."
    return True, f"Mac printer {queue}"


class CupsTransport:
    mode = "cups"

    def __init__(
        self,
        queue: str,
        *,
        timeout: float = 20.0,
        run: Callable = _default_run,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.queue = (queue or "").strip()
        if not self.queue:
            raise CupsTransportError("No Mac printer chosen (cups.queue is empty)")
        self.timeout = float(timeout)
        self.run = run
        self.sleep = sleep
        self.clock = clock

    def open(self) -> None:
        ok, detail = queue_state(self.queue, self.run)
        if not ok:
            raise CupsTransportError(detail)

    def probe(self) -> tuple[bool, str]:
        return queue_state(self.queue, self.run)

    def close(self) -> None:
        return

    def _pending(self) -> set[str] | None:
        code, out = self.run(["lpstat", "-o", self.queue])
        if code != 0 and "no entries" not in out.lower():
            return None
        return {ln.split()[0] for ln in out.splitlines() if ln.strip() and not ln[:1].isspace()}

    def _completed(self, job: str) -> bool:
        code, out = self.run(["lpstat", "-W", "completed", "-o", self.queue])
        return code == 0 and any(ln.split()[:1] == [job] for ln in out.splitlines())

    def _cancel(self, job: str) -> None:
        try:
            self.run(["cancel", job])
        except CupsTransportError:
            pass

    def write(self, data: bytes) -> int:
        code, out = self.run(
            ["lp", "-d", self.queue, "-o", "raw", "-t", "MeelMate"], data=data
        )
        match = re.search(r"request id is (\S+)", out)
        if code != 0 or not match:
            raise CupsTransportError(f"Mac printer {self.queue} refused the slip: {out.strip()[:200]}")
        job = match.group(1)
        deadline = self.clock() + self.timeout
        while True:
            pending = self._pending()
            if pending is not None and job not in pending:
                if self._completed(job):
                    return len(data)
                raise CupsTransportError(f"Mac printer {self.queue} did not print the slip (job {job} stopped).")
            ok, detail = queue_state(self.queue, self.run)
            if not ok:
                self._cancel(job)
                raise CupsTransportError(f"{detail} The slip was cancelled so it can't print late.")
            if self.clock() >= deadline:
                self._cancel(job)
                raise CupsTransportError(
                    f"Mac printer {self.queue} did not print within {int(self.timeout)} s "
                    "(is it on?). The slip was cancelled so it can't print late."
                )
            self.sleep(0.5)


# --- finding Mac printers ------------------------------------------------------------------------


def _options(queue: str, run: Callable) -> dict[str, str]:
    try:
        code, out = run(["lpoptions", "-p", queue])
    except CupsTransportError:
        return {}
    if code != 0:
        return {}
    opts: dict[str, str] = {}
    try:
        words = shlex.split(out)
    except ValueError:
        words = out.split()
    for word in words:
        key, sep, value = word.partition("=")
        if sep:
            opts[key] = value
    return opts


def list_queues(run: Callable = _default_run) -> list[dict[str, Any]]:
    """Printers added in System Settings, as Add-printer choices (``kind: system``)."""
    try:
        code, out = run(["lpstat", "-v"])
    except CupsTransportError:
        return []
    if code != 0:
        return []
    found = []
    for line in out.splitlines():
        match = re.match(r"device for (\S+):\s*(\S+)", line.strip())
        if not match:
            continue
        queue, uri = match.group(1), match.group(2)
        opts = _options(queue, run)
        name = opts.get("printer-info") or queue.replace("_", " ")
        model = opts.get("printer-make-and-model") or ""
        scheme = uri.split(":", 1)[0].lower()
        likely = bool(_RECEIPT_HINT.search(f"{queue} {name} {model}")) or scheme in ("usb", "socket", "serial")
        found.append({
            "kind": "system",
            "key": f"cups:{queue}",
            "label": name,
            "detail": "Mac printer · " + " · ".join(x for x in (model, scheme) if x),
            "likely": likely,
            "choice": {"transport": "cups", "cups": {"queue": queue, "timeout": 20.0}},
        })
    found.sort(key=lambda d: (not d["likely"], d["label"].lower()))
    return found
