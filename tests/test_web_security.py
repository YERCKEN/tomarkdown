"""Pruebas de seguridad de la capa web: CSP e inyección de nombres hostiles.

Verifica dos propiedades:
1. index.html declara una CSP que bloquea inline event handlers (sin
   'unsafe-inline') y permite 'unsafe-eval' (obligatorio para pywebview).
2. app.js aplica esc() a todos los campos de usuario antes de incluirlos
   en contextos de innerHTML.
3. Nombres hostiles (con <, >, ", ', &) dentro de un .zip se almacenan
   como cadenas literales en la capa Python, sin ser interpretados.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest

from app.api import Api

WEB_DIR = Path(__file__).parent.parent / "web"
INDEX_HTML = WEB_DIR / "index.html"
APP_JS = WEB_DIR / "app.js"


# --------------------------------------------------------------------- CSP


def _csp_content() -> str:
    """Devuelve el valor del atributo content del meta CSP, tolerando saltos de línea."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    # El meta puede estar en varias líneas; re.DOTALL para que . cruce newlines
    meta_match = re.search(
        r"<meta\b[^>]*Content-Security-Policy[^>]*>",
        html,
        re.IGNORECASE | re.DOTALL,
    )
    assert meta_match, "No se encontró el meta Content-Security-Policy en index.html"
    meta_tag = meta_match.group(0)

    # El content usa comillas dobles; dentro puede haber comillas simples (en las
    # directivas CSP como 'unsafe-eval'), así que [^"] captura hasta la comilla de cierre.
    content_match = re.search(r'content="([^"]*)"', meta_tag, re.IGNORECASE)
    if not content_match:
        content_match = re.search(r"content='([^']*)'", meta_tag, re.IGNORECASE)
    assert content_match, "No se encontró el atributo content en el meta CSP"
    return content_match.group(1)


def test_csp_meta_tag_presente():
    """index.html debe declarar un meta Content-Security-Policy."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert "Content-Security-Policy" in html


def test_csp_no_permite_unsafe_inline():
    """La CSP no debe contener 'unsafe-inline': los inline event handlers deben estar bloqueados."""
    csp = _csp_content()
    assert "'unsafe-inline'" not in csp, (
        "La CSP incluye 'unsafe-inline', lo que permitiría inline event handlers como onerror=..."
    )


def test_csp_permite_unsafe_eval():
    """La CSP debe permitir 'unsafe-eval': pywebview lo necesita para new Function() en api.js."""
    csp = _csp_content()
    assert "'unsafe-eval'" in csp, (
        "La CSP no incluye 'unsafe-eval'; pywebview usa new Function() "
        "y el puente JS→Python no funciona sin él"
    )


def test_csp_no_permite_origenes_externos():
    """La CSP no debe abrir la puerta a scripts o recursos de dominios externos."""
    csp = _csp_content()
    assert "http:" not in csp, "La CSP permite URLs http: externas"
    assert "https:" not in csp, "La CSP permite URLs https: externas"
    # '*' como comodín de host abre todos los orígenes externos
    assert " *" not in csp and not csp.startswith("*"), "La CSP usa * como comodín de origen"


def test_csp_tiene_default_src_none():
    """default-src 'none' como base más restrictiva posible."""
    csp = _csp_content()
    assert "default-src 'none'" in csp


# ----------------------------------------------------------------- análisis estático app.js


def test_app_js_aplica_esc_a_campos_de_usuario():
    """app.js aplica esc() a cada campo de usuario que puede aparecer en innerHTML.

    Comprueba la presencia de los patrones positivos: esc(campo). Esto verifica que
    los datos del sistema de archivos (nombre, extensión, error, etc.) pasan por la
    función de escape antes de interpolarse en HTML.

    Nota: member.path también aparece sin esc() en zipSignature(), que construye una
    clave de caché (string puro, no HTML). Ese uso está fuera del alcance de este test.
    """
    js = APP_JS.read_text(encoding="utf-8")

    assert "function esc(" in js, "esc() no está definida en app.js"

    campos = [
        "esc(file.name)",
        "esc(file.ext)",
        "esc(file.error)",
        "esc(node.name)",
        "esc(ZIP_STATUS_LABEL[node.status]",
        "esc(head)",
        "esc(tail)",
        "esc(file.id)",
    ]

    for campo in campos:
        assert campo in js, (
            f"No se encontró '{campo}' en app.js. "
            "Si el campo ya no existe, actualiza este test; si existe y no se escapa, es un bug."
        )


# ---------------------------------------------- nombres hostiles en zips


def _drop_event(path: str) -> dict:
    """Arma el evento de drop nativo para una sola ruta."""
    name = path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return {"dataTransfer": {"files": [{"name": name, "pywebviewFullPath": path}]}}


HOSTILE_NAMES = [
    '<img onerror="alert(1)">.txt',
    "\"'comillas'\".txt",
    "&amp;entidad.txt",
    "script>alert(1)</script.txt",
]


@pytest.mark.parametrize("member_name", HOSTILE_NAMES)
def test_nombre_hostil_en_zip_se_almacena_como_literal(tmp_path, fake_window, member_name):
    """Miembro de zip con nombre hostil: llega al store Python como cadena literal."""
    zip_path = tmp_path / "hostil.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(member_name, b"contenido de prueba")

    api = Api()
    api.attach(fake_window)
    api.on_native_drop(_drop_event(str(zip_path)))

    (entry,) = api._entries.values()
    assert entry["ext"] == "zip"
    assert entry["zip_contents"] is not None

    stored_paths = {m["path"] for m in entry["zip_contents"]}
    assert member_name in stored_paths, (
        f"El nombre hostil {member_name!r} no apareció literalmente en zip_contents.\n"
        f"Rutas encontradas: {stored_paths}"
    )


def test_zip_con_multiples_nombres_hostiles(tmp_path, fake_window):
    """Un zip con varios nombres hostiles a la vez: todos se almacenan como literales."""
    zip_path = tmp_path / "multi_hostil.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        for name in HOSTILE_NAMES:
            archive.writestr(name, b"x")
        archive.writestr("normal.txt", b"y")

    api = Api()
    api.attach(fake_window)
    api.on_native_drop(_drop_event(str(zip_path)))

    (entry,) = api._entries.values()
    stored_paths = {m["path"] for m in entry["zip_contents"]}

    for name in HOSTILE_NAMES:
        assert name in stored_paths, f"Nombre hostil {name!r} perdido en zip_contents"
    assert "normal.txt" in stored_paths


def test_nombre_hostil_en_zip_emitido_como_json_seguro(tmp_path, fake_window):
    """Los nombres hostiles viajan al front como JSON puro, sin romper el mensaje."""
    hostile = "<img onerror=\"document.title='pwned'\">.txt"
    zip_path = tmp_path / "xss.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(hostile, b"x")

    api = Api()
    api.attach(fake_window)
    api.on_native_drop(_drop_event(str(zip_path)))

    added = fake_window.events_named("files:added")
    assert added, "No se emitió el evento files:added"

    # El evento se serializa a JSON: si el nombre rompiese la serialización,
    # json.loads lanzaría en la FakeWindow y el test fallaría antes de llegar acá.
    payload = added[0]
    (file_entry,) = payload["files"]
    zip_contents = file_entry["zip_contents"]
    assert zip_contents is not None

    stored = {m["path"] for m in zip_contents}
    assert hostile in stored
