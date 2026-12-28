"""Opt-in local event summaries. No raw arguments, labels, prescriptions or paths."""

from __future__ import annotations

import hashlib
import html
import json
import math
import os
import re
import secrets
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .zos.subsystems.snapshots import Vault


class History:
    def __init__(self) -> None:
        self.folder = (
            os.getenv("ZEMAX_MCP_WORKSPACE") if os.getenv("ZEMAX_MCP_HISTORY") == "1" else None
        )
        self.run = secrets.token_hex(16)

    def event(
        self,
        operation: str,
        params: dict[str, Any],
        result: Any,
        start: float,
        failed: bool = False,
    ) -> None:
        if not self.folder:
            return
        try:
            folder = Vault(Path(self.folder)).folder()
            path = folder / (self.run + ".jsonl")
            if os.path.lexists(path) and (
                path.is_symlink()
                or not path.is_file()
                or path.stat().st_nlink != 1
                or path.stat().st_size >= 8 << 20
            ):
                return
            obj = result if isinstance(result, dict) else {}
            summary = obj.get("summary", {})
            summary = summary if isinstance(summary, dict) else {}
            design = (
                obj.get("source")
                or obj.get("design")
                or (obj.get("evidence") or {}).get("design")
                or {}
            )
            ids = [
                v
                for v in [
                    obj.get("snapshotId"),
                    obj.get("candidateId"),
                    obj.get("sourceFingerprint"),
                    obj.get("bestId"),
                    obj.get("recoveryId"),
                    obj.get("lastRecoverableId"),
                    design.get("fingerprint") if isinstance(design, dict) else None,
                ]
                if isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v)
            ]
            metrics = {
                k: v
                for src in (obj, summary)
                for k, v in src.items()
                if k
                in (
                    "cycles",
                    "yield",
                    "valid",
                    "unresolved",
                    "saturated",
                    "attempted",
                    "passed",
                    "failed",
                    "efl",
                    "power",
                )
                and type(v) in (float, int)
                and math.isfinite(v)
            }
            widths = obj.get("widths")
            if isinstance(widths, dict):
                for axis in ("X", "Y"):
                    width: Any = widths.get(f"fwhm{axis}Um")
                    if type(width) in (float, int) and math.isfinite(width) and width > 0:
                        metrics[f"fwhm{axis}Um"] = width
                key = (widths.get("design") or {}).get("fingerprint")
                if isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key):
                    ids.append(key)
            if isinstance(obj.get("checks"), list):
                metrics["findings"] = sum(r.get("status") == "FINDING" for r in obj["checks"])
            for index, rule in enumerate(obj.get("requirements", [])[:32]):
                for key in ("actual", "margin"):
                    value = rule.get(key)
                    if type(value) in (float, int) and math.isfinite(value):
                        metrics[f"r{index + 1}.{key}"] = value
            for index, item in enumerate(obj.get("history") or obj.get("designs") or []):
                metrics[f"candidate{index + 1}.eligible"] = int(item.get("score") is not None)
                metrics[f"candidate{index + 1}.regressions"] = len(item.get("auditRegressions", []))
            verdict = obj.get("verdict", summary.get("verdict"))
            disposition = (
                "ERROR"
                if failed
                else verdict
                if verdict in ("PASS", "FAIL", "UNKNOWN", "INCONCLUSIVE")
                else "RETURNED"
            )
            settings = json.dumps(params, sort_keys=True, default=lambda _: None).encode()
            row = {
                "version": 1,
                "time": datetime.now(UTC).isoformat(),
                "runId": self.run,
                "tool": "zemax_" + operation,
                "elapsedMs": round((time.monotonic() - start) * 1000),
                "settingsHash": hashlib.sha256(settings).hexdigest(),
                "ids": ids,
                "metrics": metrics,
                "warnings": len(obj.get("warnings", [])),
                "disposition": disposition,
            }
            with path.open("a", encoding="utf8") as out:
                out.write(json.dumps(row, allow_nan=False) + "\n")
        except Exception:
            # Never retry a completed native mutation because logging failed.
            return


def render(source: Path, destination: Path) -> None:
    if (
        source.suffix != ".jsonl"
        or destination.suffix != ".html"
        or source.stat().st_size > 9 << 20
    ):
        raise ValueError("expected bounded JSONL and new HTML destination")
    rows = []
    skipped = 0
    for line in source.read_text("utf8", errors="replace").splitlines():
        try:
            entry = json.loads(line)
            if not isinstance(entry, dict) or entry.get("version") != 1:
                raise ValueError
            cells = "".join(
                "<td>" + html.escape(str(entry.get(k, ""))) + "</td>"
                for k in (
                    "time",
                    "runId",
                    "tool",
                    "elapsedMs",
                    "disposition",
                    "metrics",
                    "warnings",
                    "ids",
                    "settingsHash",
                )
            )
            pair = entry.get("metrics")
            chart = ""
            if isinstance(pair, dict):
                values: list[Any] = [pair.get(k) for k in ("fwhmXUm", "fwhmYUm")]
                if all(type(v) in (float, int) and 0 < v < 1e9 for v in values):
                    chart = "".join(
                        f'<div>{axis} <meter min="0" max="{max(values)}" value="{v}"></meter>'
                        f" {v:.4g} um</div>"
                        for axis, v in zip("XY", values, strict=True)
                    )
            rows.append("<tr>" + cells + "<td>" + chart + "</td></tr>")
        except (ValueError, RecursionError):
            skipped += 1
    with destination.open("x", encoding="utf8") as f:
        f.write(
            """<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy"
content="default-src 'none';style-src 'unsafe-inline'">
<title>Optical runs</title><style>body{font:14px system-ui;margin:2rem}
td,th{padding:.6rem;vertical-align:top;overflow-wrap:anywhere}
tr:nth-child(even){background:#eef4f8}</style><h1>Optical run timeline</h1>"""
        )
        f.write(
            f"<p>{len(rows)} events · {skipped} incomplete or invalid records skipped."
            " RETURNED is not a pass.</p><table><tr><th>UTC<th>Run<th>Tool<th>ms<th>Disposition"
            "<th>Metrics<th>Warnings<th>Design/artifact IDs<th>Settings<th>FWHM per row</tr>"
            + "".join(rows)
            + "</table>"
        )


if __name__ == "__main__":
    import sys

    render(Path(sys.argv[1]), Path(sys.argv[2]))
