"""Instrucciones para conectar el servidor MCP a un cliente de IA.

Arma los textos de la pantalla «Conectar a una IA»: un prompt para que un agente
(Claude Code, por ejemplo) haga la instalación, y el comando y el JSON para
hacerla a mano. Solo genera texto: no toca la configuración de ningún cliente.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

RELEASES_URL = "https://github.com/YERCKEN/tomarkdown/releases/latest"

#: Donde lo deja el instalador. Se usa si esta copia de la app no trae el servidor.
DEFAULT_SERVER = r"C:\Program Files\ToMarkdown\tomarkdown-mcp.exe"

#: Donde Windows guarda la carpeta elegida al instalar. El identificador es el
#: `AppId` de `packaging/windows/installer.iss`.
UNINSTALL_KEY = (
    r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    r"\{9195F4F7-F57C-4CCD-935A-734E6716DDFB}_is1"
)

#: Va el comando entero y no solo la clave: en Git Bash, la terminal de Claude Code
#: en Windows, `reg query ... /v` falla porque convierte `/v` en una ruta.
FIND_INSTALL_COMMAND = (
    f"powershell -NoProfile -Command \"(Get-ItemProperty '{UNINSTALL_KEY}').InstallLocation\""
)

#: Lo que se muestra en lugar de la carpeta mientras no se elige una.
FOLDER_PLACEHOLDER = r"C:\ruta\de\tu\carpeta"


def bundled_server() -> str | None:
    """Ruta del servidor que acompaña a esta copia de la app, o `None`.

    Desde el código no hay ejecutable, y puede faltar si alguien movió el `.exe`
    fuera de su carpeta.
    """
    if not getattr(sys, "frozen", False):
        return None
    name = "tomarkdown-mcp.exe" if os.name == "nt" else "tomarkdown-mcp"
    server = Path(sys.executable).with_name(name)
    return str(server) if server.is_file() else None


def folder_problem(folder: str) -> str | None:
    """Motivo por el que la carpeta no sirve para `--allow-dir`, o `None`."""
    if re.match(r"^[\\/]{2}", folder):
        return "El servidor no admite carpetas de red. Elige una de este equipo."
    if re.fullmatch(r"[A-Za-z]:[\\/]*|/", folder):
        return "Elige una carpeta concreta, no el disco entero."
    return None


def build_setup(server: str | None, folder: str | None) -> dict:
    """Textos listos para copiar.

    :param server: Ruta del ejecutable; `None` si esta copia no lo trae.
    :param folder: Carpeta permitida; `None` si todavía no se eligió. En ese caso
        el prompt pide al agente que la pregunte.
    :returns: `share_prompt` es para otra persona: no lleva rutas de este equipo.
    """
    exe = server or DEFAULT_SERVER
    command, entry = _client_setup(exe, folder)

    return {
        "included": server is not None,
        "folder": folder or "",
        "command": command,
        "config": json.dumps({"mcpServers": entry}, ensure_ascii=False, indent=2),
        "prompt": _prompt(exe, folder),
        "share_prompt": _prompt(DEFAULT_SERVER, None),
    }


def _client_setup(exe: str, folder: str | None) -> tuple[str, dict]:
    """Comando de Claude Code y entrada de `mcpServers`."""
    target = folder or FOLDER_PLACEHOLDER
    command = f'claude mcp add --scope user tomarkdown -- "{exe}" --allow-dir "{target}"'
    return command, {"tomarkdown": {"command": exe, "args": ["--allow-dir", target]}}


def _prompt(exe: str, folder: str | None) -> str:
    command, entry = _client_setup(exe, folder)
    default_step = "" if exe == DEFAULT_SERVER else f"\n   - Mira en {DEFAULT_SERVER}"
    if folder:
        folder_line = folder
        folder_step = "Si no existe, pregúntame antes de crearla."
    else:
        folder_line = "todavía no la elegí"
        folder_step = (
            "Pregúntame cuál usar y espera mi respuesta. Tiene que ser una carpeta "
            "concreta de este equipo: ni un disco entero, ni toda mi carpeta de "
            f"usuario, ni una ruta de red. Ponla donde dice {FOLDER_PLACEHOLDER}."
        )

    return f"""\
Conecta el servidor MCP de ToMarkdown a mi cliente de IA. ToMarkdown convierte \
PDF, Word, Excel y otros documentos a Markdown en mi equipo, sin internet. El \
servidor funciona por stdio y solo está disponible en Windows.

DATOS
- Servidor: {exe}
- Carpeta que podrá leer: {folder_line}

PASOS
1. Comprueba que existe el servidor en esa ruta. Si no está, búscalo en este \
orden y usa la ruta que encuentres en los demás pasos:{default_step}
   - Mira en la carpeta donde se instaló, que te da este comando: \
{FIND_INSTALL_COMMAND}
   - Si sigue sin aparecer, pregúntame en qué carpeta tengo ToMarkdown: puede \
ser la versión portable.
   Si encuentras ToMarkdown.exe sin tomarkdown-mcp.exe al lado, es una versión \
antigua y hay que actualizarla. Si no tengo ToMarkdown o hay que actualizarlo, \
dame este enlace y espera a que termine: {RELEASES_URL}
2. Revisa la carpeta. {folder_step}
3. Mira si ya hay un servidor MCP llamado «tomarkdown». Si lo hay, muéstrame su \
configuración y pregúntame antes de cambiarla.
4. Agrégalo según el cliente que uso:
   - Claude Code, para todos mis proyectos:
     {command}
   - Claude Desktop: haz una copia de claude_desktop_config.json y agrega esto \
dentro de "mcpServers", sin borrar lo que ya tenga:
     {json.dumps(entry, ensure_ascii=False)}
   - Otro cliente: agrega un servidor MCP por stdio con ese mismo comando y \
esos argumentos.
5. Comprueba que conecta. En Claude Code, con: claude mcp list
6. Dime que abra una sesión nueva o reinicie el cliente, y dame una frase de \
ejemplo para probarlo con un archivo de esa carpeta.

LÍMITES
- No des acceso a otras carpetas ni cambies otros servidores.
- Recuérdame que el texto de los documentos que lea le llega a la IA.
"""
