import json
import time
from pathlib import Path

import pytest

from zemax_mcp.history import History, render


def test_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZEMAX_MCP_WORKSPACE", str(tmp_path))
    monkeypatch.delenv("ZEMAX_MCP_HISTORY", raising=False)
    History().event("status", {}, None, time.monotonic())
    assert not list(tmp_path.iterdir())
    monkeypatch.setenv("ZEMAX_MCP_HISTORY", "1")
    log = History()
    log.event(
        "verify_spec",
        {"source": "secret.zos"},
        {"verdict": "FAIL", "label": "secret", "efl": 16},
        time.monotonic(),
    )
    log.event("huygens_psf", {}, {"widths": {"fwhmXUm": 1.0, "fwhmYUm": 2.0}}, time.monotonic())
    p = next(tmp_path.rglob("*.jsonl"))
    assert "secret" not in p.read_text()
    with p.open("a") as f:
        f.write(json.dumps({"version": 1, "tool": "<script>bad()</script>"}) + "\n{")
    out = tmp_path / "index.html"
    render(p, out)
    s = out.read_text("utf8")
    assert s.count("<meter ") == 2
    assert "<script>" not in s and "&lt;script&gt;" in s and "1 incomplete" in s
    with pytest.raises(FileExistsError):
        render(p, out)
