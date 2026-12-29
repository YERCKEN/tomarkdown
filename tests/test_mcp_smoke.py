"""Tests de scripts/mcp_smoke.py.

Cubre _verify (unitario), run_smoke con subprocess mockeado y los modos de
fallo: timeout, salida inmediata, salida basura, respuestas faltantes.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.mcp_smoke import _ndjson, _parse_ndjson, _verify, run_smoke

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_responses(
    *,
    proto: str = "2025-11-25",
    tool_names: list[str] | None = None,
    pdf_is_error: bool = False,
    pdf_text: str = "# Muestra de ToMarkdown",
    outside_is_error: bool = True,
) -> list[dict]:
    if tool_names is None:
        tool_names = ["convert_file", "list_supported_formats"]

    return [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "tomarkdown-mcp", "version": "0.4.0"},
                "instructions": "...",
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {"tools": [{"name": n} for n in tool_names]},
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "result": {
                "isError": pdf_is_error,
                "content": [{"type": "text", "text": "" if pdf_is_error else pdf_text}],
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "result": {
                "isError": outside_is_error,
                "content": [{"type": "text", "text": "Acceso denegado"}],
            },
        },
    ]


def _ndjson_responses(**kwargs) -> str:
    return _ndjson(_make_responses(**kwargs))


def _completed(
    stdout: str = "", returncode: int = 0, stderr: str = ""
) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


# ---------------------------------------------------------------------------
# _ndjson / _parse_ndjson
# ---------------------------------------------------------------------------


def test_ndjson_round_trip():
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "ping"}]
    text = _ndjson(msgs)
    parsed = _parse_ndjson(text)
    assert parsed == msgs


def test_parse_ndjson_ignores_blank_lines():
    text = '\n\n{"a":1}\n\n{"b":2}\n\n'
    result = _parse_ndjson(text)
    assert result == [{"a": 1}, {"b": 2}]


def test_parse_ndjson_raises_on_garbage():
    with pytest.raises(json.JSONDecodeError):
        _parse_ndjson("esto no es json\n")


# ---------------------------------------------------------------------------
# _verify: unitario
# ---------------------------------------------------------------------------


def test_verify_ok():
    ok, msg = _verify(_make_responses())
    assert ok, msg


def test_verify_no_initialize():
    responses = [r for r in _make_responses() if r.get("id") != 1]
    ok, msg = _verify(responses)
    assert not ok
    assert "initialize" in msg


def test_verify_initialize_error():
    responses = _make_responses()
    responses[0] = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "fallo"}}
    ok, msg = _verify(responses)
    assert not ok
    assert "initialize" in msg


def test_verify_no_protocol_version():
    responses = _make_responses()
    responses[0]["result"]["protocolVersion"] = ""
    ok, msg = _verify(responses)
    assert not ok
    assert "protocolVersion" in msg


def test_verify_no_tools_list():
    responses = [r for r in _make_responses() if r.get("id") != 2]
    ok, msg = _verify(responses)
    assert not ok
    assert "tools/list" in msg


def test_verify_missing_convert_file_tool():
    ok, msg = _verify(_make_responses(tool_names=["list_supported_formats"]))
    assert not ok
    assert "convert_file" in msg


def test_verify_missing_list_formats_tool():
    ok, msg = _verify(_make_responses(tool_names=["convert_file"]))
    assert not ok
    assert "list_supported_formats" in msg


def test_verify_no_pdf_response():
    responses = [r for r in _make_responses() if r.get("id") != 3]
    ok, msg = _verify(responses)
    assert not ok
    assert "PDF" in msg


def test_verify_pdf_is_error():
    ok, msg = _verify(_make_responses(pdf_is_error=True))
    assert not ok
    assert "isError" in msg


def test_verify_pdf_empty_text():
    ok, msg = _verify(_make_responses(pdf_text=""))
    assert not ok
    assert "texto del documento" in msg


def test_verify_no_outside_rejection():
    responses = [r for r in _make_responses() if r.get("id") != 4]
    ok, msg = _verify(responses)
    assert not ok
    assert "carpeta" in msg


def test_verify_outside_not_rejected():
    ok, msg = _verify(_make_responses(outside_is_error=False))
    assert not ok
    assert "isError" in msg


# ---------------------------------------------------------------------------
# run_smoke: subprocess mockeado
# ---------------------------------------------------------------------------


@pytest.fixture
def _exe(tmp_path) -> Path:
    """Exe ficticio: solo necesita existir."""
    exe = tmp_path / "tomarkdown-mcp.exe"
    exe.write_bytes(b"fake")
    return exe


@pytest.fixture
def _samples(tmp_path) -> Path:
    """Carpeta de muestras con un PDF mínimo."""
    d = tmp_path / "samples"
    d.mkdir()
    # PDF mínimo válido (como el que genera gen_selfcheck_samples)
    (d / "muestra.pdf").write_bytes(b"%PDF-1.4 smoke test")
    return d


def test_run_smoke_ok(_exe, _samples):
    with patch("scripts.mcp_smoke.subprocess.run") as mock_run:
        mock_run.return_value = _completed(stdout=_ndjson_responses())
        ok, msg = run_smoke(_exe, _samples)
    assert ok, msg
    mock_run.assert_called_once()
    # Verifica que se pasa --allow-dir con la carpeta de muestras
    args, kwargs = mock_run.call_args
    cmd = args[0]
    assert "--allow-dir" in cmd
    assert str(_samples) in cmd


def test_run_smoke_timeout(_exe, _samples):
    with patch("scripts.mcp_smoke.subprocess.run") as mock_run:
        mock_run.side_effect = subprocess.TimeoutExpired(cmd=[], timeout=5)
        ok, msg = run_smoke(_exe, _samples, timeout=5)
    assert not ok
    assert "5s" in msg


def test_run_smoke_nonzero_exit(_exe, _samples):
    with patch("scripts.mcp_smoke.subprocess.run") as mock_run:
        mock_run.return_value = _completed(returncode=1, stderr="ImportError: no module")
        ok, msg = run_smoke(_exe, _samples)
    assert not ok
    assert "código 1" in msg


def test_run_smoke_garbage_output(_exe, _samples):
    with patch("scripts.mcp_smoke.subprocess.run") as mock_run:
        mock_run.return_value = _completed(stdout="esto no es json\nni esto")
        ok, msg = run_smoke(_exe, _samples)
    assert not ok
    assert "NDJSON" in msg


def test_run_smoke_no_output(_exe, _samples):
    """El servidor sale con código 0 pero no produce ninguna respuesta."""
    with patch("scripts.mcp_smoke.subprocess.run") as mock_run:
        mock_run.return_value = _completed(stdout="")
        ok, msg = run_smoke(_exe, _samples)
    assert not ok
    assert "respuestas" in msg


def test_run_smoke_exe_not_found(_samples):
    ok, msg = run_smoke(Path("/no/existe/tomarkdown-mcp.exe"), _samples)
    assert not ok


def test_run_smoke_outside_rejection(_exe, _samples):
    """La ruta fuera de carpeta se rechaza (isError=True en la respuesta 4)."""
    with patch("scripts.mcp_smoke.subprocess.run") as mock_run:
        mock_run.return_value = _completed(stdout=_ndjson_responses(outside_is_error=True))
        ok, msg = run_smoke(_exe, _samples)
    assert ok, msg


def test_run_smoke_outside_not_rejected_fails(_exe, _samples):
    """Si el servidor NO rechaza la ruta fuera de carpeta, el test falla."""
    with patch("scripts.mcp_smoke.subprocess.run") as mock_run:
        mock_run.return_value = _completed(stdout=_ndjson_responses(outside_is_error=False))
        ok, msg = run_smoke(_exe, _samples)
    assert not ok
    assert "isError" in msg
