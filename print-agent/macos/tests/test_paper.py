"""Agent 0.8.0: paper from Superadmin (print-agent.md § Paper from superadmin) — run from
print-agent/macos:

    python -m unittest discover -s tests -v

The heartbeat response's ``paper_mm`` (58 | 80) wins over ``paper:`` in config from the next
job; null goes back to the config; an explicit ``cols:`` still wins for columns. The heartbeat
meta, status.json, test page and preview use the effective paper.
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_agent as base  # noqa: E402  (module import: its tests are not collected twice)

import meelmate_print.agent as agent_mod  # noqa: E402
from meelmate_print.agent import Agent, status_paper  # noqa: E402
from meelmate_print.config import load_config  # noqa: E402
from meelmate_print.render import to_text  # noqa: E402

MISSING = object()


class PaperApi(base.FakeApi):
    """FakeApi whose heartbeat response carries ``paper_mm`` (unless MISSING: older server)."""

    def __init__(self, paper=MISSING, **kw):
        super().__init__(**kw)
        self.paper = paper

    def heartbeat(self, **kw):
        data = super().heartbeat(**kw)
        if self.paper is not MISSING:
            data["paper_mm"] = self.paper
        return data


def make(paper=MISSING, jobs=None, status_file=None, **cfg_kw):
    logs: list[str] = []
    clock = base.Clock()
    agent = Agent(
        base.cfg(**cfg_kw), base.FakeTransport(), api=PaperApi(paper, jobs=jobs),
        status_file=status_file, app="mac", clock=clock, sleep=lambda s: None, log=logs.append,
    )
    return agent, clock, logs


def paper_logs(logs: list[str]) -> list[str]:
    return [line for line in logs if line.startswith("paper ->")]


class RenderSpy:
    """Records the ``cols`` each job is rendered with."""

    def __enter__(self):
        self.cols: list[int] = []
        self.real = agent_mod.render_job

        def spy(job, cols=32, **kw):
            self.cols.append(cols)
            return self.real(job, cols=cols, **kw)

        agent_mod.render_job = spy
        return self

    def __exit__(self, *exc):
        agent_mod.render_job = self.real


class ServerPaperTests(unittest.TestCase):
    def test_superadmin_paper_wins_from_the_next_job(self):
        agent, _, logs = make(paper=80, jobs=[base.fixture("kot_bar.json")])
        agent.start()
        self.assertEqual((agent.paper_mm, agent.cols, agent.paper_from), (80, 48, "superadmin"))
        self.assertEqual(paper_logs(logs), ["paper -> 80mm (from Superadmin), 48 cols"])
        self.assertEqual(agent.api.heartbeats[0]["meta"]["paper_mm"], 58)  # sent before it knew
        with RenderSpy() as spy:
            agent.tick()
        self.assertEqual(spy.cols, [48])
        # The change is reported right away (heartbeat due), not at the next 10 s tick.
        self.assertEqual(agent.api.heartbeats[-1]["meta"]["paper_mm"], 80)
        self.assertEqual(paper_logs(logs), ["paper -> 80mm (from Superadmin), 48 cols"])  # once

    def test_explicit_cols_in_config_still_wins(self):
        agent, _, _ = make(paper=80, paper_mm=58, cols=42, cols_override=42)
        agent.start()
        self.assertEqual((agent.paper_mm, agent.cols), (80, 42))

    def test_58_on_an_80_config(self):
        agent, _, _ = make(paper=58, paper_mm=80, cols=48)
        agent.start()
        self.assertEqual((agent.paper_mm, agent.cols), (58, 32))

    def test_null_goes_back_to_config_and_each_change_logs_once(self):
        agent, clock, logs = make(paper=80, paper_mm=58, cols=32)
        agent.start()
        for _ in range(3):
            clock.t += 11
            agent.tick()
        agent.api.paper = None
        clock.t += 11
        agent.tick()
        self.assertEqual((agent.paper_mm, agent.cols, agent.paper_from), (58, 32, "config"))
        for _ in range(3):
            clock.t += 11
            agent.tick()
        self.assertEqual(
            paper_logs(logs),
            ["paper -> 80mm (from Superadmin), 48 cols", "paper -> 58mm (from config), 32 cols"],
        )
        self.assertEqual(agent.api.heartbeats[-1]["meta"]["paper_mm"], 58)

    def test_missing_key_or_other_values_change_nothing(self):
        agent, clock, logs = make()  # older server: no paper_mm at all
        agent.start()
        self.assertEqual((agent.paper_mm, agent.cols, agent.paper_from), (58, 32, "config"))
        agent.api.paper = 80
        clock.t += 11
        agent.tick()
        for bad in (72, "58", True, 58.5, [80], MISSING):
            with self.subTest(bad=bad):
                agent.api.paper = bad
                clock.t += 11
                agent.tick()
                self.assertEqual((agent.paper_mm, agent.cols), (80, 48))
        self.assertEqual(len(paper_logs(logs)), 1)

    def test_failed_heartbeat_keeps_the_paper(self):
        agent, clock, _ = make(paper=80)
        agent.start()
        agent.api.heartbeat_error = "HTTP 502: bad gateway"
        clock.t += 11
        agent.tick()
        self.assertFalse(agent.api_ok)
        self.assertEqual(agent.paper_mm, 80)


class StatusPaperTests(unittest.TestCase):
    def test_status_json_and_status_paper(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.json"
            agent, _, _ = make(paper=80, status_file=path)
            agent.start()
            data = json.loads(path.read_text())
            self.assertEqual((data["paper_mm"], data["cols"], data["paper_from"]), (80, 48, "superadmin"))
            self.assertEqual(status_paper(base.cfg(), path), (80, 48))
            # Config cols: still wins; config paper: config.yaml is fresher than status.json.
            self.assertEqual(status_paper(base.cfg(cols=42, cols_override=42), path), (80, 42))
            path.write_text(json.dumps({"paper_mm": 80, "cols": 48, "paper_from": "config"}))
            self.assertEqual(status_paper(base.cfg(), path), (58, 32))
            path.write_text("{not json")
            self.assertEqual(status_paper(base.cfg(), path), (58, 32))
        self.assertEqual(status_paper(base.cfg(paper_mm=80, cols=48), None), (80, 48))
        self.assertEqual(status_paper(base.cfg(), Path(tmp) / "gone.json"), (58, 32))


class ConfigColsTests(unittest.TestCase):
    def load(self, text: str):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(text, encoding="utf-8")
            return load_config(path)

    def test_explicit_cols_is_remembered(self):
        c = self.load("paper: 58\ncols: 42\n")
        self.assertEqual((c.paper_mm, c.cols, c.cols_override), (58, 42, 42))
        c = self.load("paper: 80mm\n")
        self.assertEqual((c.paper_mm, c.cols, c.cols_override), (80, 48, None))
        c = self.load("paper: 58\ncols: 99\n")  # out of range: ignored, like render.paper_cols
        self.assertEqual((c.cols, c.cols_override), (32, None))


class TestPageTests(unittest.TestCase):
    def test_page_fits_the_paper(self):
        from meelmate_print.__main__ import test_page_doc

        for paper, cols in ((58, 32), (80, 48), (80, 42)):
            with self.subTest(paper=paper, cols=cols):
                lines = to_text(test_page_doc("USB TEST OK", paper, cols)).splitlines()
                self.assertIn("-" * cols, lines)
                self.assertIn(f"Paper {paper}mm - {cols} columns", [ln.strip() for ln in lines])
                self.assertIn("USB TEST OK", [ln.strip() for ln in lines])
                self.assertTrue(all(len(ln) <= cols for ln in lines))

    def run_main(self, *args: str) -> str:
        from meelmate_print.__main__ import main

        out = io.StringIO()
        with redirect_stdout(out):
            main(list(args))
        return out.getvalue()

    def test_cli_test_page_and_preview_use_the_superadmin_paper(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.yaml"
            config.write_text("token: t\ntransport: dry-run\npaper: 58\n", encoding="utf-8")
            status = Path(tmp) / "status.json"
            status.write_text(json.dumps({"paper_mm": 80, "cols": 48, "paper_from": "superadmin"}))
            out = self.run_main("--config", str(config), "--test-page", "--status-file", str(status))
            self.assertIn("paper=80mm/48col", out)
            out = self.run_main("--config", str(config), "--test-page")
            self.assertIn("paper=58mm/32col", out)
            out = self.run_main(
                "--config", str(config), "--test-page", "--status-file", str(status), "--width", "58"
            )
            self.assertIn("paper=58mm/32col", out)

            bill = str(base.FIXTURES / "bill_gst.json")
            wide = self.run_main("--config", str(config), "--preview", bill, "--status-file", str(status))
            self.assertIn("-" * 48, wide.splitlines())
            self.assertTrue(all(len(ln) <= 48 for ln in wide.splitlines()))
            narrow = self.run_main("--config", str(config), "--preview", bill)
            self.assertNotIn("-" * 48, narrow.splitlines())
            self.assertTrue(all(len(ln) <= 32 for ln in narrow.splitlines()))


if __name__ == "__main__":
    unittest.main()
