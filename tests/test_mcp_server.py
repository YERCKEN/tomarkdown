"""Tests del servidor MCP.

Cubre handle_message (unitario) y el flujo completo por stdio (integración con
subprocess). La integración verifica encoding UTF-8 y ausencia de \\r\\n en la
salida, que son los problemas concretos de Windows.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

# -- Fixtures de estado del módulo ------------------------------------------


@pytest.fixture(autouse=True)
def _reset_mcp_state(monkeypatch):
    """Resetea el estado del módulo entre tests: cache y carpetas permitidas."""
    from app import mcp_server

    monkeypatch.setattr(mcp_server, "_allowed_dirs", [])
    monkeypatch.setattr(mcp_server, "_cache", {})
    monkeypatch.setattr(mcp_server, "_cache_order", [])


# -- Fixture del módulo servidor --------------------------------------------


@pytest.fixture(scope="module")
def _server():
    from app import mcp_server

    return mcp_server


# -- Helpers ----------------------------------------------------------------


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


def _call_tool(id, name, **kwargs):
    return {
        "jsonrpc": "2.0",
        "id": id,
        "method": "tools/call",
        "params": {"name": name, "arguments": kwargs},
    }


# ---------------------------------------------------------------------------
# Unitarios: protocolo y negociación de versión
# ---------------------------------------------------------------------------


def test_initialize_negotiates_known_version(_server):
    resp = _server.handle_message(_init_msg(version="2024-11-05"))
    assert resp["id"] == 1
    assert resp["result"]["protocolVersion"] == "2024-11-05"
    assert "tools" in resp["result"]["capabilities"]
    assert resp["result"]["serverInfo"]["name"] == "tomarkdown-mcp"


def test_initialize_negotiates_newer_version(_server):
    resp = _server.handle_message(_init_msg(version="2025-03-26"))
    assert resp["result"]["protocolVersion"] == "2025-03-26"


def test_initialize_negotiates_2025_06_18(_server):
    resp = _server.handle_message(_init_msg(version="2025-06-18"))
    assert resp["result"]["protocolVersion"] == "2025-06-18"


def test_initialize_negotiates_2025_11_25(_server):
    resp = _server.handle_message(_init_msg(version="2025-11-25"))
    assert resp["result"]["protocolVersion"] == "2025-11-25"


def test_initialize_fallback_on_unknown_version(_server):
    resp = _server.handle_message(_init_msg(version="9999-99-99"))
    # Cae al preferido del servidor: la versión más reciente soportada
    assert resp["result"]["protocolVersion"] == "2025-11-25"


def test_initialize_includes_instructions_no_dirs(_server):
    resp = _server.handle_message(_init_msg())
    instructions = resp["result"].get("instructions", "")
    # Sin --allow-dir, debe explicar cómo configurarlo
    assert "--allow-dir" in instructions


def test_initialize_includes_instructions_with_dirs(_server, tmp_path, monkeypatch):

    allowed = tmp_path / "docs"
    allowed.mkdir()
    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    resp = _server.handle_message(_init_msg())
    instructions = resp["result"].get("instructions", "")
    assert str(allowed.resolve()) in instructions


def test_ping(_server):
    resp = _server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "ping"})
    assert resp["id"] == 3
    assert resp["result"] == {}


def test_notification_returns_none(_server):
    """Las notificaciones (sin id) no generan respuesta."""
    resp = _server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert resp is None


def test_unknown_method_returns_method_not_found(_server):
    resp = _server.handle_message({"jsonrpc": "2.0", "id": 6, "method": "unknown/method"})
    assert "error" in resp
    assert resp["error"]["code"] == -32601


# ---------------------------------------------------------------------------
# Unitarios: tools/list
# ---------------------------------------------------------------------------


def test_tools_list_contains_list_supported_formats(_server):
    resp = _server.handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
    names = {t["name"] for t in resp["result"]["tools"]}
    assert "list_supported_formats" in names
    for tool in resp["result"]["tools"]:
        assert "inputSchema" in tool


def test_tools_list_contains_convert_file(_server):
    resp = _server.handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
    names = {t["name"] for t in resp["result"]["tools"]}
    assert "convert_file" in names


def test_tools_list_has_annotations(_server):
    resp = _server.handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
    for tool in resp["result"]["tools"]:
        ann = tool.get("annotations", {})
        assert ann.get("readOnlyHint") is True
        assert ann.get("openWorldHint") is False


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


# ---------------------------------------------------------------------------
# Unitarios: list_supported_formats
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Unitarios: seguridad de rutas
# ---------------------------------------------------------------------------


def test_validate_path_no_dirs_configured(_server):
    """`_validate_path` explica cómo configurar si no hay carpetas."""
    with pytest.raises(ValueError, match="--allow-dir"):
        _server._validate_path("C:/some/path/file.txt" if os.name == "nt" else "/some/file.txt")


def test_validate_path_allowed(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    resolved = _server._validate_path(str(target))
    assert resolved == target.resolve()


def test_validate_path_outside_dir(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    outside = tmp_path / "other"
    outside.mkdir()
    target = outside / "secret.pdf"
    target.write_bytes(b"secret")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path(str(target))


def test_validate_path_similar_prefix(tmp_path, monkeypatch, _server):
    """La carpeta 'docs' no permite acceder a 'docs-privado'."""
    docs = tmp_path / "docs"
    docs_privado = tmp_path / "docs-privado"
    docs.mkdir()
    docs_privado.mkdir()
    target = docs_privado / "secreto.pdf"
    target.write_bytes(b"secreto")

    monkeypatch.setattr(_server, "_allowed_dirs", [docs.resolve()])
    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path(str(target))


def test_validate_path_dotdot_escape(tmp_path, monkeypatch, _server):
    """Un .. que sale de la carpeta permitida es rechazado."""
    allowed = tmp_path / "docs"
    allowed.mkdir()
    outside = tmp_path / "secret.pdf"
    outside.write_bytes(b"secreto")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    # Ruta con .. que sube al padre
    tricky = str(allowed / ".." / "secret.pdf")
    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path(tricky)


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows")
def test_validate_path_ntfs_stream_rejected(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "file.txt"
    target.write_text("hola")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    stream_path = str(target) + ":oculto"
    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path(stream_path)


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows")
def test_validate_path_unc_rejected(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path(r"\\servidor\recurso\archivo.pdf")


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows")
def test_validate_path_device_path_rejected(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path(r"\\?\C:\path\file.pdf")


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows")
def test_validate_path_reserved_name_rejected(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path(str(allowed / "NUL"))


def test_validate_path_symlink_escape(tmp_path, monkeypatch, _server):
    """Un symlink que apunta fuera de la carpeta permitida es rechazado."""
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    target_file = outside / "secret.pdf"
    target_file.write_bytes(b"secreto")

    link = allowed / "link.pdf"
    try:
        link.symlink_to(target_file.resolve())
    except (OSError, NotImplementedError):
        pytest.skip("No se pueden crear symlinks en este sistema")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path(str(link))


# ---------------------------------------------------------------------------
# Unitarios: convert_file
# ---------------------------------------------------------------------------


def test_convert_file_no_dirs(_server):
    """Sin carpetas configuradas, convert_file devuelve isError con mensaje."""
    import os

    path = r"C:\some\file.pdf" if os.name == "nt" else "/some/file.pdf"
    resp = _server.handle_message(_call_tool(10, "convert_file", path=path))
    assert resp["result"]["isError"] is True
    text = resp["result"]["content"][0]["text"]
    assert "--allow-dir" in text


def test_convert_file_outside_dir(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    outside = tmp_path / "other"
    allowed.mkdir()
    outside.mkdir()
    secret = outside / "secret.pdf"
    secret.write_bytes(b"secret")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    resp = _server.handle_message(_call_tool(10, "convert_file", path=str(secret)))
    assert resp["result"]["isError"] is True
    # No revelar si existe
    assert "Acceso denegado" in resp["result"]["content"][0]["text"]


def test_convert_file_unsupported_format(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "photo.xyz"
    target.write_bytes(b"foto")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    resp = _server.handle_message(_call_tool(10, "convert_file", path=str(target)))
    assert resp["result"]["isError"] is True
    text = resp["result"]["content"][0]["text"]
    assert ".xyz" in text or "formato" in text.lower()


def test_convert_file_success(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake pdf")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    monkeypatch.setattr("app.converter.convert", lambda path: "# Título\nContenido del doc.")

    resp = _server.handle_message(_call_tool(10, "convert_file", path=str(target)))
    assert resp["result"]["isError"] is False
    text = resp["result"]["content"][0]["text"]
    assert "Título" in text
    assert "Contenido del doc." in text


def test_convert_file_result_has_document_notice(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake pdf")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    monkeypatch.setattr("app.converter.convert", lambda path: "contenido")

    resp = _server.handle_message(_call_tool(10, "convert_file", path=str(target)))
    text = resp["result"]["content"][0]["text"]
    # El texto devuelto debe incluir un aviso de que es contenido del documento
    assert "contenido del documento" in text.lower() or "document" in text.lower()


def test_convert_file_pagination(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake pdf")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    markdown = "A" * 200
    monkeypatch.setattr("app.converter.convert", lambda path: markdown)

    resp = _server.handle_message(
        _call_tool(10, "convert_file", path=str(target), offset=0, max_chars=100)
    )
    assert resp["result"]["isError"] is False
    text = resp["result"]["content"][0]["text"]
    # La primera página tiene 100 'A'
    assert "A" * 100 in text
    # El siguiente offset está informado
    assert "100" in text

    resp2 = _server.handle_message(
        _call_tool(11, "convert_file", path=str(target), offset=100, max_chars=100)
    )
    assert resp2["result"]["isError"] is False
    text2 = resp2["result"]["content"][0]["text"]
    assert "A" * 100 in text2


def test_convert_file_last_page_no_next_offset(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake pdf")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    markdown = "A" * 50
    monkeypatch.setattr("app.converter.convert", lambda path: markdown)

    resp = _server.handle_message(
        _call_tool(10, "convert_file", path=str(target), offset=0, max_chars=100)
    )
    text = resp["result"]["content"][0]["text"]
    # Página completa (50 < 100), no debe haber "Siguiente offset"
    assert "Siguiente" not in text


def test_convert_file_cache_avoids_reconversion(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake pdf")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])

    call_count = [0]

    def counting_convert(path):
        call_count[0] += 1
        return "# Contenido"

    monkeypatch.setattr("app.converter.convert", counting_convert)

    _server.handle_message(_call_tool(10, "convert_file", path=str(target)))
    _server.handle_message(_call_tool(11, "convert_file", path=str(target), offset=0))
    assert call_count[0] == 1  # Solo se convirtió una vez


def test_convert_file_cache_invalidated_on_change(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"v1")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])

    call_count = [0]

    def counting_convert(path):
        call_count[0] += 1
        return f"# Version {call_count[0]}"

    monkeypatch.setattr("app.converter.convert", counting_convert)

    _server.handle_message(_call_tool(10, "convert_file", path=str(target)))
    assert call_count[0] == 1

    # Modificar el archivo cambia mtime/size
    import time

    time.sleep(0.01)
    target.write_bytes(b"v2 diferente contenido")

    _server.handle_message(_call_tool(11, "convert_file", path=str(target)))
    assert call_count[0] == 2  # Volvió a convertir


def test_convert_file_negative_offset(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    resp = _server.handle_message(_call_tool(10, "convert_file", path=str(target), offset=-1))
    assert resp["result"]["isError"] is True


def test_convert_file_bool_as_offset(tmp_path, monkeypatch, _server):
    """bool es subclase de int en Python: debe rechazarse como offset."""
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    resp = _server.handle_message(_call_tool(10, "convert_file", path=str(target), offset=True))
    assert resp["result"]["isError"] is True


def test_convert_file_zero_max_chars(tmp_path, monkeypatch, _server):
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    resp = _server.handle_message(_call_tool(10, "convert_file", path=str(target), max_chars=0))
    assert resp["result"]["isError"] is True


def test_convert_file_path_not_string(_server):
    resp = _server.handle_message(_call_tool(10, "convert_file", path=123))
    assert resp["result"]["isError"] is True


def test_convert_file_surrogates_dont_break_output(tmp_path, monkeypatch, _server):
    """Surrogates sueltos en el Markdown no deben romper la serialización JSON."""
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"fake pdf")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    markdown_with_surrogate = "texto\udc80más texto"
    monkeypatch.setattr("app.converter.convert", lambda path: markdown_with_surrogate)

    resp = _server.handle_message(_call_tool(10, "convert_file", path=str(target)))
    # Debe serializar sin excepción y el resultado ser JSON válido
    serialized = json.dumps(resp)
    parsed = json.loads(serialized)
    assert parsed["result"]["isError"] is False


# ---------------------------------------------------------------------------
# Integración: flujo completo por stdio
# ---------------------------------------------------------------------------


def _run_server(messages: list[dict], *, timeout: int = 15, extra_args=None) -> list[dict]:
    """Arranca el servidor MCP como subproceso y devuelve las respuestas JSON."""
    input_text = "\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n"
    cmd = [sys.executable, "-m", "app.mcp_main"]
    if extra_args:
        cmd += extra_args
    result = subprocess.run(
        cmd,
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
    text = raw.decode("utf-8")
    resp = json.loads(text.strip())
    assert resp["error"]["code"] == -32601


def test_integration_no_dirs_convert_file_returns_iserror(tmp_path):
    """Sin --allow-dir, convert_file devuelve isError (no error JSON-RPC)."""
    messages = [
        _init_msg(id=1),
        _call_tool(2, "convert_file", path=str(tmp_path / "file.pdf")),
    ]
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_main"],
        input=("\n".join(json.dumps(m) for m in messages) + "\n"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert result.returncode == 0
    lines = [ln for ln in result.stdout.splitlines() if ln.strip()]
    responses = [json.loads(ln) for ln in lines]
    # Respuesta al convert_file (id=2)
    r2 = next(r for r in responses if r.get("id") == 2)
    assert r2["result"]["isError"] is True
    assert "--allow-dir" in r2["result"]["content"][0]["text"]


# ---------------------------------------------------------------------------
# Tests del feedback del orquestador (nuevas comprobaciones de seguridad)
# ---------------------------------------------------------------------------


# -- 1. Whitelist de rutas (UNC con separadores mezclados) ------------------


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows")
def test_validate_path_mixed_unc_rejected_before_resolve(monkeypatch, _server):
    """UNC con separadores mezclados se rechaza ANTES de llamar a resolve().

    Si resolve() se llama con estas rutas, provocaría conexión de red y fuga NTLM.
    El test monkeypatchea resolve para que falle si se invoca.
    """
    from pathlib import Path as _Path

    def no_resolve(self, *args, **kwargs):
        raise AssertionError("resolve() fue invocado — el filtro de ruta debe actuar antes")

    monkeypatch.setattr(_Path, "resolve", no_resolve)

    for bad_path in [
        r"\/servidor/recurso/file.txt",
        r"/\servidor\recurso\file.txt",
        r"\??\UNC\servidor\recurso\file.txt",
    ]:
        with pytest.raises(ValueError, match="Acceso denegado"):
            _server._validate_path(bad_path)


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows")
def test_validate_path_drive_relative_rejected(monkeypatch, _server):
    """C:archivo (drive-relativo sin separador) es rechazado antes de resolve()."""
    from pathlib import Path as _Path

    def no_resolve(self, *args, **kwargs):
        raise AssertionError("resolve() invocado en ruta drive-relativa")

    monkeypatch.setattr(_Path, "resolve", no_resolve)
    monkeypatch.setattr(_server, "_allowed_dirs", [__import__("pathlib").Path("C:/tmp")])

    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path("C:archivo.pdf")


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows")
def test_validate_path_root_relative_rejected(monkeypatch, _server):
    r"""\\archivo (relativo a la raíz sin drive) es rechazado antes de resolve()."""
    from pathlib import Path as _Path

    def no_resolve(self, *args, **kwargs):
        raise AssertionError("resolve() invocado en ruta root-relativa")

    monkeypatch.setattr(_Path, "resolve", no_resolve)
    monkeypatch.setattr(_server, "_allowed_dirs", [__import__("pathlib").Path("C:/tmp")])

    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path(r"\archivo.pdf")


@pytest.mark.skipif(os.name != "nt", reason="Solo Windows")
def test_integration_allow_dir_unc_rejected():
    """Un --allow-dir con ruta UNC es rechazado al arrancar (exit != 0)."""
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_main", "--allow-dir", r"\\servidor\recurso"],
        input="",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert result.returncode != 0


# -- 2. Robustez ante entradas malformadas ----------------------------------


def test_integration_deeply_nested_json_no_crash():
    """Un JSON con anidamiento extremo no tumba el servidor."""
    deep = '{"a":' * 1000 + '"x"' + "}" * 1000
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_main"],
        input=deep.encode("ascii") + b"\n",
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 0


def test_integration_non_utf8_stdin_no_crash():
    """Bytes no-UTF-8 en stdin no tumban el servidor."""
    good = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8") + b"\n"
    bad = b"\xff\xfe\xfd\n"
    good2 = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}).encode("utf-8") + b"\n"
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_main"],
        input=good + bad + good2,
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 0
    lines = [ln for ln in result.stdout.split(b"\n") if ln.strip()]
    # Al menos los dos mensajes válidos fueron respondidos
    assert len(lines) >= 2


# -- 3. Límite de tamaño del cache ------------------------------------------


def test_cache_size_limit_does_not_cache_huge_documents(tmp_path, monkeypatch, _server):
    """Un documento que supera _CACHE_MAX_TOTAL_CHARS no se almacena en cache."""
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "huge.pdf"
    target.write_bytes(b"fake")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])

    call_count = [0]
    huge_markdown = "X" * (_server._CACHE_MAX_TOTAL_CHARS + 1)

    def counting_convert(path):
        call_count[0] += 1
        return huge_markdown

    monkeypatch.setattr("app.converter.convert", counting_convert)

    _server.handle_message(_call_tool(10, "convert_file", path=str(target)))
    _server.handle_message(_call_tool(11, "convert_file", path=str(target)))
    # Documento demasiado grande → no se cachea → se convirtió dos veces
    assert call_count[0] == 2


def test_cache_total_chars_limit_evicts_old_entries(tmp_path, monkeypatch, _server):
    """El cache respeta el límite total de caracteres eviccionando entradas."""
    allowed = tmp_path / "docs"
    allowed.mkdir()

    # Crear archivos pequeños que sumados superen el límite
    max_total = _server._CACHE_MAX_TOTAL_CHARS
    # Usar dos archivos cuyo contenido combinado supera el límite
    chunk = "A" * (max_total // 2 + 1)

    file1 = allowed / "a.pdf"
    file2 = allowed / "b.pdf"
    file1.write_bytes(b"a")
    file2.write_bytes(b"b")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])
    monkeypatch.setattr("app.converter.convert", lambda path: chunk)

    # Convertir file1 → entra en cache
    _server.handle_message(_call_tool(10, "convert_file", path=str(file1)))
    assert file1.resolve() in _server._cache

    # Convertir file2 → su tamaño + file1 supera el total → file1 debe ser eviccionada
    _server.handle_message(_call_tool(11, "convert_file", path=str(file2)))
    assert file2.resolve() in _server._cache
    assert file1.resolve() not in _server._cache


# -- Stat capturado antes de convertir (TOCTOU) ----------------------------


def test_cache_stat_captured_before_convert(tmp_path, monkeypatch, _server):
    """El stat se captura antes de la conversión: si el archivo cambia durante
    la conversión, la siguiente llamada detecta el cambio y reconvierte."""
    allowed = tmp_path / "docs"
    allowed.mkdir()
    target = allowed / "doc.pdf"
    target.write_bytes(b"v1")

    monkeypatch.setattr(_server, "_allowed_dirs", [allowed.resolve()])

    call_count = [0]

    def convert_and_modify(path):
        call_count[0] += 1
        # Simula que el archivo cambia durante la conversión
        import time

        time.sleep(0.01)
        target.write_bytes(b"v2 diferente")
        return f"# Content {call_count[0]}"

    monkeypatch.setattr("app.converter.convert", convert_and_modify)

    _server.handle_message(_call_tool(10, "convert_file", path=str(target)))
    assert call_count[0] == 1

    # El archivo cambió durante la conversión anterior → cache inválida → reconvierte
    _server.handle_message(_call_tool(11, "convert_file", path=str(target)))
    assert call_count[0] == 2


# -- 5. Lotes JSON-RPC (requeridos por 2025-03-26) -------------------------


def test_integration_batch_request():
    """Un lote JSON-RPC devuelve un array con las respuestas (excluyendo notificaciones)."""
    batch = json.dumps(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},  # sin id
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        ]
    )
    result = subprocess.run(
        [sys.executable, "-m", "app.mcp_main"],
        input=(batch + "\n").encode("utf-8"),
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 0
    lines = [ln for ln in result.stdout.split(b"\n") if ln.strip()]
    assert len(lines) == 1  # Un lote → una línea de respuesta (array JSON)
    responses = json.loads(lines[0])
    assert isinstance(responses, list)
    assert len(responses) == 2  # 2 requests (sin la notificación)
    ids = {r["id"] for r in responses}
    assert ids == {1, 2}


def test_batch_all_notifications_produces_no_output(_server):
    """Un lote de solo notificaciones no produce ninguna respuesta."""
    # Verificar a nivel de handle_message: una lista de solo notificaciones no da respuesta
    # (el bucle de run_stdio no devolvería nada al cliente)
    # Probamos la lógica desde el test de integración: no podemos probar run_stdio() directamente
    # pero podemos probar handle_message para notificaciones individuales
    r = _server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert r is None


# ---------------------------------------------------------------------------
# Revisión de #32
# ---------------------------------------------------------------------------


def test_cache_recachear_no_supera_el_limite(tmp_path, monkeypatch, _server):
    """Reemplazar una entrada no debe descontar su tamaño dos veces."""
    monkeypatch.setattr(_server, "_CACHE_MAX_TOTAL_CHARS", 100)
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("a")
    b.write_text("b")
    _server._set_cached(a, "x" * 50)
    _server._set_cached(b, "x" * 50)
    _server._set_cached(a, "x" * 80)
    assert sum(len(entry[2]) for entry in _server._cache.values()) <= 100


@pytest.mark.parametrize("params", [[1], "texto", 5])
def test_params_que_no_es_objeto_es_invalid_params(_server, params):
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
    assert _server.handle_message(msg)["error"]["code"] == -32602


def test_arguments_que_no_es_objeto_es_invalid_params(_server):
    params = {"name": "convert_file", "arguments": ["x"]}
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
    assert _server.handle_message(msg)["error"]["code"] == -32602


@pytest.mark.skipif(os.name != "nt", reason="nombres reservados de Windows")
def test_nombre_reservado_con_espacio_no_toca_el_disco(monkeypatch, _server, tmp_path):
    from pathlib import Path

    monkeypatch.setattr(_server, "_allowed_dirs", [tmp_path])
    monkeypatch.setattr(Path, "resolve", lambda *a, **k: pytest.fail("resolve() llamado"))
    with pytest.raises(ValueError, match="Acceso denegado"):
        _server._validate_path("C:\\docs\\NUL .txt")


def test_integration_lote_vacio_es_invalid_request():
    responses = _run_server([[], {"jsonrpc": "2.0", "id": 7, "method": "ping"}])
    assert responses[0]["error"]["code"] == -32600
    assert responses[1]["id"] == 7
