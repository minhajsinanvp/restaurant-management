"""Plain-text preview of a print job — no printer, no API.

    python -m meelmate_print.preview payload.json --width 58
    python -m meelmate_print --preview payload.json --width 80
    python -m meelmate_print.preview job.json --escpos out.bin   # raw bytes too

The JSON can be a whole PrintJob (``{"kind": "bill", "payload": {...}}``), an API
envelope (``{"data": {...}}``) or a bare payload (kind guessed, or ``--kind``).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from meelmate_print.render import build_job, paper_cols, to_escpos, to_text


def guess_kind(payload: dict) -> str:
    if payload.get("doc") == "sales_statement":
        return "sales_statement"
    if payload.get("doc") == "expense_voucher":
        return "expense_voucher"
    if "pulse_on_ms" in payload or payload.get("reason") in ("cash_payment", "no_sale"):
        return "drawer_kick"
    if payload.get("document_title") == "CREDIT NOTE" or "credit_note_number" in payload:
        return "credit_note"
    if "sales" in payload and payload.get("kind") in ("x", "z"):
        return "z_report"
    if "from_table" in payload and "to_table" in payload:
        return "kot_move"
    if "invoice_number" in payload or "grand_total" in payload or "total" in payload:
        return "bill"
    return "kot"


def load_job(path: str | Path, kind: str | None = None) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "data" in raw and isinstance(raw["data"], dict):
        raw = raw["data"]  # API envelope
    if isinstance(raw, dict) and "payload" in raw and isinstance(raw["payload"], dict):
        job = dict(raw)
        if kind:
            job["kind"] = kind
        return job
    # A Z report snapshot also carries "kind" ("z"/"x"), so it is never a job kind.
    return {"kind": kind or guess_kind(raw), "payload": raw}


def preview(
    path: str | Path,
    width: int | str = 58,
    kind: str | None = None,
    kot_layout=None,
    cols: int | None = None,
) -> str:
    """``cols`` overrides the paper's columns (e.g. an explicit ``cols:`` in config)."""
    job = load_job(path, kind)
    return to_text(build_job(job, cols=paper_cols(width, cols), kot_layout=kot_layout))


def _layout_from_config(path: str | None):
    if not path:
        return None
    from meelmate_print.config import load_config

    return load_config(path).kot_layout


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="MeelMate print preview (plain text)")
    parser.add_argument("payload", help="Job / payload JSON file")
    parser.add_argument("--width", default="58", help="Paper: 58 (32 cols) or 80 (48 cols)")
    parser.add_argument("--cols", type=int, default=None, help="Override columns")
    parser.add_argument(
        "--kind",
        choices=["bill", "kot", "kot_move", "credit_note", "z_report", "drawer_kick", "expense_voucher", "sales_statement"],
        default=None,
    )
    parser.add_argument("--escpos", default=None, help="Also write raw ESC/POS bytes here")
    parser.add_argument(
        "--config", default=None, help="config.yaml whose kot_layout (per station) to apply"
    )
    args = parser.parse_args(argv)
    job = load_job(args.payload, args.kind)
    cols = paper_cols(args.width, args.cols)
    doc = build_job(job, cols=cols, kot_layout=_layout_from_config(args.config))
    sys.stdout.write(to_text(doc))
    if args.escpos:
        Path(args.escpos).write_bytes(to_escpos(doc))
        print(f"[wrote {args.escpos}]", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
