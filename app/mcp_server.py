"""Servidor MCP mínimo por stdio para ToMarkdown.

Protocolo: MCP 2024-11-05, transporte stdio (NDJSON — una línea JSON por
mensaje). Implementa solo los métodos que un cliente real necesita:

  initialize               negociación de versión + capacidades
  notifications/initialized  notificación del cliente (sin respuesta)
  ping                     keepalive
  tools/list               lista de herramientas disponibles
  tools/call               invoca una herramienta
  <método desconocido>     JSON-RPC -32601 MethodNotFound

Encaje con Windows
------------------
La consola de Windows usa CP-1252. Los pipes de subprocess tampoco garantizan
UTF-8. Por eso run_stdio() reconfigura explícitamente stdin y stdout a UTF-8
sin saltos de línea extra (newline='\\n') antes de leer o escribir nada. Esto
evita que un \r\n rompa el framing NDJSON del lado del cliente.

Captura de stdout por librerías
--------------------------------
Ninguna de las importaciones de este módulo (config, json, sys) produce salida
en stdout. Cuando en #32 se agregue el converter real, la importación de
markitdown/onnxruntime tampoco produce stdout (verificado en tests).
"""

from __future__ import annotations

import json
import sys
from typing import Any

from app.config import SUPPORTED_EXTENSIONS, __version__

# Versiones del protocolo MCP que este servidor acepta
_SUPPORTED_PROTOCOL_VERSIONS: frozenset[str] = frozenset({"2024-11-05", "2025-03-26"})
# Versión preferida cuando el cliente pide una que no conocemos
_PREFERRED_VERSION = "2024-11-05"

# Herramientas expuestas (spike: solo list_supported_formats)
_TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_supported_formats",
        "description": (
            "Lista los formatos de archivo que ToMarkdown puede convertir a Markdown. "
            "Devuelve la extensión y el nombre legible de cada formato."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    }
]


# ---------------------------------------------------------------------------
# Primitivas JSON-RPC
# ---------------------------------------------------------------------------


def _result(id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id, "result": result}


def _error(id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}}


# ---------------------------------------------------------------------------
# Despachador de mensajes
# ---------------------------------------------------------------------------


def handle_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Procesa un mensaje JSON-RPC y devuelve la respuesta, o None si es notificación.

    Las notificaciones no tienen ``id`` y el protocolo MCP prohíbe responderlas.
    """
    method: str = msg.get("method", "")
    id = msg.get("id")  # None para notificaciones
    params: dict[str, Any] = msg.get("params") or {}

    # Notificaciones: sin id, sin respuesta
    if id is None:
        return None

    if method == "initialize":
        client_ver: str = params.get("protocolVersion", "")
        negotiated = (
            client_ver if client_ver in _SUPPORTED_PROTOCOL_VERSIONS else _PREFERRED_VERSION
        )
        return _result(
            id,
            {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "tomarkdown-mcp", "version": __version__},
            },
        )

    if method == "ping":
        return _result(id, {})

    if method == "tools/list":
        return _result(id, {"tools": _TOOLS})

    if method == "tools/call":
        name: str = params.get("name", "")
        args: dict = params.get("arguments") or {}
        return _dispatch_tool(id, name, args)

    return _error(id, -32601, f"Método desconocido: {method!r}")


def _dispatch_tool(id: Any, name: str, args: dict) -> dict[str, Any]:
    if name == "list_supported_formats":
        lines = [f"- .{ext}: {label}" for ext, label in sorted(SUPPORTED_EXTENSIONS.items())]
        text = "Formatos soportados por ToMarkdown:\n\n" + "\n".join(lines)
        return _result(id, {"content": [{"type": "text", "text": text}], "isError": False})

    return _error(id, -32602, f"Herramienta desconocida: {name!r}")


# ---------------------------------------------------------------------------
# Bucle principal
# ---------------------------------------------------------------------------


def run_stdio() -> None:
    """Lee mensajes NDJSON de stdin y escribe respuestas en stdout.

    Reconfigura stdin/stdout a UTF-8 con newline='\\n' para evitar los problemas
    de CP-1252 y \\r\\n en la consola de Windows.
    """
    sys.stdin.reconfigure(encoding="utf-8")
    # newline='\n': al escribir '\n' sale '\n', no '\r\n'
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            response = _error(None, -32700, "Parse error")
            print(json.dumps(response, ensure_ascii=False), flush=True)
            continue

        if not isinstance(msg, dict):
            response = _error(None, -32600, "Invalid Request")
            print(json.dumps(response, ensure_ascii=False), flush=True)
            continue

        response = handle_message(msg)
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)
