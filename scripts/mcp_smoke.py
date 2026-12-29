"""Smoke test del ejecutable tomarkdown-mcp empaquetado.

Uso:
    uv run python scripts/mcp_smoke.py <exe> <carpeta_de_muestras>

Envía initialize, tools/list, una conversión real de PDF y el rechazo de una
ruta fuera de la carpeta permitida. Sale con código 0 si todo está bien,
distinto de 0 si algo falla. Tiene un límite de tiempo configurable; si el
ejecutable tarda más, el test falla.

Los errores de smoke test van a stderr; la función run_smoke es importable
desde tests/test_mcp_smoke.py.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

#: Texto que `gen_selfcheck_samples.py` escribe en cada muestra.
EXPECTED_TEXT = "Muestra de ToMarkdown"


def _ndjson(messages: list[dict]) -> str:
    return "\n".join(json.dumps(m, ensure_ascii=True) for m in messages) + "\n"


def _parse_ndjson(text: str) -> list[dict]:
    result = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            result.append(json.loads(line))
    return result


def run_smoke(
    exe: Path | str,
    samples_dir: Path | str,
    *,
    timeout: int = 60,
) -> tuple[bool, str]:
    """Ejecuta el smoke test contra el exe dado.

    Devuelve ``(ok, mensaje)``. ``ok=True`` si todo pasó; ``False`` con un
    mensaje de error descriptivo en caso contrario. Nunca lanza excepciones.
    """
    exe = Path(exe)
    samples_dir = Path(samples_dir)
    pdf_path = samples_dir / "muestra.pdf"

    # Archivo que existe pero está fuera de la carpeta permitida
    fd, outside_str = tempfile.mkstemp(suffix=".pdf", prefix="mcp_smoke_out_")
    try:
        os.write(fd, b"%PDF-1.4 smoke outside")
        os.close(fd)
        outside_path = Path(outside_str)

        ok, msg = _run_requests(exe, samples_dir, pdf_path, outside_path, timeout=timeout)
    finally:
        try:
            os.unlink(outside_str)
        except OSError:
            pass

    return ok, msg


def _run_requests(
    exe: Path,
    samples_dir: Path,
    pdf_path: Path,
    outside_path: Path,
    *,
    timeout: int,
) -> tuple[bool, str]:
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "mcp_smoke", "version": "0"},
            },
        },
        # Notificación: sin id, el servidor no responde
        {
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "convert_file",
                "arguments": {"path": str(pdf_path)},
            },
        },
        # Ruta fuera de la carpeta permitida
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "convert_file",
                "arguments": {"path": str(outside_path)},
            },
        },
    ]

    try:
        proc = subprocess.run(
            [str(exe), "--allow-dir", str(samples_dir)],
            input=_ndjson(messages),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, f"El ejecutable no respondió en {timeout}s"
    except FileNotFoundError:
        return False, f"Ejecutable no encontrado: {exe}"
    except Exception as exc:  # noqa: BLE001
        return False, f"Error al lanzar el servidor: {exc}"

    if proc.returncode != 0:
        stderr_preview = (proc.stderr or "")[:500]
        return False, f"El servidor salió con código {proc.returncode}. stderr: {stderr_preview}"

    try:
        responses = _parse_ndjson(proc.stdout)
    except json.JSONDecodeError as exc:
        preview = (proc.stdout or "")[:300]
        return False, f"stdout no es NDJSON válido: {exc}. stdout: {preview!r}"

    if not responses:
        return False, f"El servidor no produjo respuestas. stdout: {proc.stdout!r}"

    return _verify(responses)


def _verify(responses: list[dict]) -> tuple[bool, str]:
    by_id = {r.get("id"): r for r in responses if "id" in r}

    # 1. initialize
    r1 = by_id.get(1)
    if r1 is None:
        return False, "No hay respuesta al initialize"
    if "error" in r1:
        return False, f"initialize devolvió error: {r1['error']}"
    proto = r1.get("result", {}).get("protocolVersion", "")
    if not proto:
        return False, f"initialize sin protocolVersion: {r1}"

    # 2. tools/list
    r2 = by_id.get(2)
    if r2 is None:
        return False, "No hay respuesta a tools/list"
    if "error" in r2:
        return False, f"tools/list devolvió error: {r2['error']}"
    tools = r2.get("result", {}).get("tools", [])
    tool_names = {t.get("name") for t in tools}
    for expected in ("convert_file", "list_supported_formats"):
        if expected not in tool_names:
            return False, f"'{expected}' no está en tools/list: {tool_names}"

    # 3. convert_file en PDF
    r3 = by_id.get(3)
    if r3 is None:
        return False, "No hay respuesta a convert_file (PDF)"
    if "error" in r3:
        return False, f"convert_file (PDF) devolvió error JSON-RPC: {r3['error']}"
    result3 = r3.get("result", {})
    if result3.get("isError"):
        content = result3.get("content") or []
        msg = content[0].get("text", "") if content else ""
        return False, f"convert_file (PDF) devolvió isError: {msg}"
    content = result3.get("content") or []
    # El servidor añade un aviso y metadatos: que haya texto no prueba la conversión.
    if not content or EXPECTED_TEXT not in content[0].get("text", ""):
        return False, "convert_file (PDF) no devolvió el texto del documento"

    # 4. rechazo fuera de carpeta
    r4 = by_id.get(4)
    if r4 is None:
        return False, "No hay respuesta al rechazo fuera de carpeta"
    result4 = r4.get("result", {})
    if not result4.get("isError"):
        return False, "Una ruta fuera de la carpeta no fue rechazada (isError debe ser True)"

    return True, "OK"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("uso: mcp_smoke.py <exe> <carpeta_de_muestras>", file=sys.stderr)
        return 2

    exe = Path(argv[0])
    samples_dir = Path(argv[1])

    if not exe.exists():
        print(f"Error: ejecutable no encontrado: {exe}", file=sys.stderr)
        return 2
    if not samples_dir.is_dir():
        print(f"Error: carpeta de muestras no encontrada: {samples_dir}", file=sys.stderr)
        return 2

    ok, message = run_smoke(exe, samples_dir)
    if ok:
        print(f"mcp_smoke: OK ({exe.name})")
    else:
        print(f"mcp_smoke: FAIL — {message}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
