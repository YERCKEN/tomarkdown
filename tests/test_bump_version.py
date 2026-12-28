"""Pruebas del núcleo puro de `scripts/bump_version.py`.

La parte de git (`commit`, `tag`) no se prueba: acá solo el parseo, el salto de
SemVer y el reemplazo de la línea.
"""

from __future__ import annotations

import io

import pytest

from scripts import bump_version
from scripts.bump_version import bump, parse_version, replace_version

CONFIG_SNIPPET = """from __future__ import annotations

__version__ = "1.4.2"

APP_NAME = "ToMarkdown"
"""


def test_parse_version_lee_la_linea():
    assert parse_version(CONFIG_SNIPPET) == (1, 4, 2)


def test_parse_version_sin_linea_falla():
    with pytest.raises(ValueError):
        parse_version("APP_NAME = 'x'\n")


@pytest.mark.parametrize(
    "part, expected",
    [
        ("major", "2.0.0"),
        ("minor", "1.5.0"),
        ("patch", "1.4.3"),
    ],
)
def test_bump(part, expected):
    assert bump((1, 4, 2), part) == expected


def test_bump_salto_invalido():
    with pytest.raises(ValueError):
        bump((1, 4, 2), "mayor")


def test_replace_version_solo_toca_esa_linea():
    result = replace_version(CONFIG_SNIPPET, "1.5.0")

    assert '__version__ = "1.5.0"' in result
    assert '__version__ = "1.4.2"' not in result
    assert 'APP_NAME = "ToMarkdown"' in result
    assert result.count("__version__") == 1


def test_replace_version_sin_linea_falla():
    with pytest.raises(ValueError):
        replace_version("nada que ver\n", "1.5.0")


def test_no_falla_en_una_consola_cp1252(tmp_path, monkeypatch):
    """La consola por defecto de Windows no puede imprimir los emojis del script."""
    config = tmp_path / "config.py"
    config.write_text('__version__ = "1.2.3"\n', encoding="utf-8")
    salida = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(bump_version, "REPO", tmp_path)
    monkeypatch.setattr(bump_version, "CONFIG", config)
    monkeypatch.setattr(bump_version, "_git", lambda *_: "")
    monkeypatch.setattr("sys.stdout", salida)

    assert bump_version.main(["minor"]) == 0
    assert '"1.3.0"' in config.read_text(encoding="utf-8")
