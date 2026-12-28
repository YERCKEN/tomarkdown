"""Tests del servidor MCP mínimo.

Cubre handle_message (unitario) y el flujo completo por stdio (integración con
subprocess). La integración verifica encoding UTF-8 y ausencia de \r\n en la
salida, que son los problemas concretos de Windows.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

# -- Unitarios: handle_message ------------------------------------------------


@pytest.fixture(scope="module")
def _server():
    from app import mcp_server

    return mcp_server


def _init_msg(id=1, version="2024-11-05"):
    return {
        "jsonrpc": "2.0",
        "id": id,
        "method": "initialize",
        "params": {
            "protocolVersion": version,
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "0"},
        },
    }


def test_initialize_negotiates_known_version(_server):
    resp = _server.handle_message(_init_msg(version="2024-11-05"))
    assert resp["id"] == 1
    assert resp["result"]["protocolVersion"] == "2024-11-05"
    assert "tools" in resp["result"]["capabilities"]
    assert resp["result"]["serverInfo"]["name"] == "tomarkdown-mcp"


def test_initialize_negotiates_newer_version(_server):
    resp = _server.handle_message(_init_msg(version="2025-03-26"))
    assert resp["result"]["protocolVersion"] == "2025-03-26"


def test_initialize_fallback_on_unknown_version(_server):
    resp = _server.handle_message(_init_msg(version="9999-99-99"))
    # Cae al preferido del servidor
    assert resp["result"]["protocolVersion"] == "2024-11-05"


def test_ping(_server):
    resp = _server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "ping"})
    assert resp["id"] == 3
    assert resp["result"] == {}


def test_tools_list_contains_list_supported_formats(_server):
    resp = _server.handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
    names = {t["name"] for t in resp["result"]["tools"]}
    assert "list_supported_formats" in names
    # Cada herramienta tiene inputSchema
    for tool in resp["result"]["tools"]:
        assert "inputSchema" in tool


def test_tools_call_list_supported_formats(_server):
    resp = _server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "list_supported_formats", "arguments": {}},
        }
    )
    content = resp["result"]["content"]
    assert len(content) >= 1
    text = content[0]["text"]
    assert ".pdf" in text
    assert ".docx" in text
    assert resp["result"]["isError"] is False


def test_notification_returns_none(_server):
    """Las notificaciones (sin id) no generan respuesta."""
    resp = _server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert resp is None


def test_unknown_method_returns_method_not_found(_server):
    resp = _server.handle_message({"jsonrpc": "2.0", "id": 6, "method": "unknown/method"})
    assert "error" in resp
    assert resp["error"]["code"] == -32601


def test_tools_call_unknown_tool_returns_invalid_params(_server):
    resp = _server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "no_existe", "arguments": {}},
        }
    )
    assert "error" in resp
    assert resp["error"]["code"] == -32602


# -- Integración: flujo completo por stdio ------------------------------------


def _run_server(messages: list[dict], *, timeout: int = 15) -> list[dict]:
    """Arranca el servidor MCP como subproceso y devuelve las respuestas JSON."""
    input_text = "\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n"
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_main"],
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    lines = [ln for ln in result.stdout.splitlines() if ln.strip()]
    return [json.loads(ln) for ln in lines]


def test_integration_full_flow():
    messages = [
        _init_msg(id=1),
        # Notificación: no genera respuesta
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "list_supported_formats", "arguments": {}},
        },
    ]
    responses = _run_server(messages)
    assert len(responses) == 3  # 4 mensajes – 1 notificación = 3 respuestas

    r1, r2, r3 = responses
    assert r1["id"] == 1 and "protocolVersion" in r1["result"]
    assert r2["id"] == 2 and "tools" in r2["result"]
    assert r3["id"] == 3 and r3["result"]["isError"] is False


def test_integration_no_crlf_in_output():
    """El servidor no emite \\r\\n (Windows console): una línea por mensaje, solo \\n."""
    messages = [_init_msg(id=1)]
    input_bytes = (json.dumps(messages[0]) + "\n").encode("utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_main"],
        input=input_bytes,
        capture_output=True,
        # Sin text=True: leer bytes para detectar \r
        timeout=15,
    )
    assert b"\r" not in result.stdout, "stdout contiene \\r (problema de CRLF)"


def test_integration_parse_error_on_invalid_json():
    """Una línea inválida devuelve JSON-RPC parse error (-32700)."""
    input_text = "esto no es json\n"
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_main"],
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    lines = [ln for ln in result.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    resp = json.loads(lines[0])
    assert resp["error"]["code"] == -32700


def test_integration_utf8_in_response():
    """Las respuestas salen como UTF-8 (tildes y caracteres españoles sin escaping)."""
    messages = [{"jsonrpc": "2.0", "id": 1, "method": "unknown/método"}]
    input_text = json.dumps(messages[0], ensure_ascii=False) + "\n"
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_main"],
        input=input_text.encode("utf-8"),
        capture_output=True,
        timeout=15,
    )
    raw = result.stdout
    # El JSON de respuesta tiene que ser decodificable como UTF-8
    text = raw.decode("utf-8")
    resp = json.loads(text.strip())
    assert resp["error"]["code"] == -32601
