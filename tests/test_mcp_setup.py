"""Pruebas de `app.mcp_setup`: textos para conectar el servidor MCP."""

from __future__ import annotations

import json
import sys

import pytest

from app import config, mcp_setup
from app.api import Api

SERVER = r"D:\Apps\ToMarkdown\tomarkdown-mcp.exe"
FOLDER = r"C:\Users\Ana\Documents\Para la IA"


def test_con_carpeta_los_tres_textos_llevan_las_rutas_reales():
    setup = mcp_setup.build_setup(SERVER, FOLDER)

    assert setup["included"] is True
    assert setup["folder"] == FOLDER
    assert setup["command"].endswith(f'-- "{SERVER}" --allow-dir "{FOLDER}"')
    assert setup["command"] in setup["prompt"]
    server = json.loads(setup["config"])["mcpServers"]["tomarkdown"]
    assert server == {"command": SERVER, "args": ["--allow-dir", FOLDER]}
    assert mcp_setup.FOLDER_PLACEHOLDER not in setup["prompt"]


def test_el_json_del_prompt_es_valido():
    prompt = mcp_setup.build_setup(SERVER, FOLDER)["prompt"]
    line = next(line for line in prompt.splitlines() if line.strip().startswith("{"))

    assert json.loads(line)["tomarkdown"]["args"] == ["--allow-dir", FOLDER]


def test_sin_carpeta_el_prompt_pide_preguntarla():
    setup = mcp_setup.build_setup(SERVER, None)

    assert setup["folder"] == ""
    assert "Pregúntame cuál usar" in setup["prompt"]
    assert mcp_setup.FOLDER_PLACEHOLDER in setup["command"]


def test_sin_servidor_usa_la_ruta_del_instalador():
    setup = mcp_setup.build_setup(None, None)

    assert setup["included"] is False
    assert mcp_setup.DEFAULT_SERVER in setup["command"]


@pytest.mark.parametrize("folder", ["C:\\", "d:/", "C:", "/", r"\\srv\docs", "//srv/docs"])
def test_carpetas_que_no_sirven(folder):
    assert mcp_setup.folder_problem(folder)


@pytest.mark.parametrize("folder", [FOLDER, "C:/docs", "/home/ana/docs"])
def test_carpetas_validas(folder):
    assert mcp_setup.folder_problem(folder) is None


def test_bundled_server(tmp_path, monkeypatch):
    assert mcp_setup.bundled_server() is None  # desde el código

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "ToMarkdown.exe"))
    assert mcp_setup.bundled_server() is None  # empaquetada, pero sin el servidor al lado

    name = "tomarkdown-mcp.exe" if sys.platform == "win32" else "tomarkdown-mcp"
    (tmp_path / name).touch()
    assert mcp_setup.bundled_server() == str(tmp_path / name)


def test_si_no_encuentra_el_servidor_pregunta_antes_de_pedir_instalarlo():
    prompt = mcp_setup.build_setup(SERVER, FOLDER)["prompt"]

    order = [
        prompt.index(SERVER),
        prompt.index(mcp_setup.DEFAULT_SERVER),
        prompt.index(mcp_setup.FIND_INSTALL_COMMAND),
        prompt.index("pregúntame en qué carpeta tengo ToMarkdown"),
        prompt.index(mcp_setup.RELEASES_URL),
    ]
    assert order == sorted(order)


def test_la_clave_del_registro_es_la_del_instalador():
    app_id = mcp_setup.UNINSTALL_KEY.rsplit("\\", 1)[1].removesuffix("_is1")
    script = (config.base_path() / "packaging/windows/installer.iss").read_text(encoding="utf-8")

    assert f"AppId={{{app_id}" in script


def test_el_prompt_para_compartir_no_lleva_rutas_de_este_equipo():
    share = mcp_setup.build_setup(SERVER, FOLDER)["share_prompt"]

    assert SERVER not in share
    assert FOLDER not in share
    assert mcp_setup.DEFAULT_SERVER in share
    assert "Pregúntame cuál usar" in share


# ------------------------------------------------------------------------- Api


class _Window:
    def __init__(self, result):
        self.result = result

    def create_file_dialog(self, *_args, **_kwargs):
        return self.result


def _api(result) -> Api:
    api = Api()
    api.attach(_Window(result))
    return api


def test_pick_mcp_folder_devuelve_los_textos_con_la_carpeta():
    setup = _api((FOLDER,)).pick_mcp_folder()

    assert setup["folder"] == FOLDER
    assert FOLDER in setup["prompt"]


def test_pick_mcp_folder_cancelado():
    assert _api(None).pick_mcp_folder() is None


def test_pick_mcp_folder_rechaza_un_disco_entero():
    assert _api(("C:\\",)).pick_mcp_folder() == {"error": mcp_setup.folder_problem("C:\\")}


def test_get_mcp_setup_no_elige_carpeta():
    assert Api().get_mcp_setup()["folder"] == ""
