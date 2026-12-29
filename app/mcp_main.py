"""Punto de entrada del servidor MCP de ToMarkdown.

Binario de consola separado (console=True en build.spec), sin GUI, sin
importar pywebview. Habla MCP 2024-11-05 / 2025-03-26 / 2025-06-18 / 2025-11-25
por stdio.

Uso:
    tomarkdown-mcp [--allow-dir <carpeta>] ...
    tomarkdown-mcp --help
    tomarkdown-mcp --version

    python -m app.mcp_main   # en desarrollo
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

#: Solo se aceptan rutas absolutas con letra de unidad en Windows.
_WIN_DRIVE_ABS_RE: re.Pattern[str] = re.compile(r"^[A-Za-z][:][\\/]")


def main() -> None:
    # Reconfigura stderr a UTF-8 antes de cualquier salida, para que el
    # subprocess que lo captura con encoding="utf-8" pueda leerlo sin errores.
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, TypeError):
            pass

    from app.config import __version__

    parser = argparse.ArgumentParser(
        prog="tomarkdown-mcp",
        description=(
            "Servidor MCP para ToMarkdown: convierte documentos a Markdown por stdio. "
            "Sin --allow-dir el servidor arranca pero rechaza todas las conversiones."
        ),
    )
    parser.add_argument(
        "--allow-dir",
        dest="allow_dirs",
        action="append",
        default=[],
        metavar="CARPETA",
        help="Carpeta de la que se permite leer archivos. Repetible.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"tomarkdown-mcp {__version__}",
    )

    args = parser.parse_args()

    # Validar y resolver cada --allow-dir antes de arrancar el servidor
    resolved_dirs: list[Path] = []
    for raw in args.allow_dirs:
        # En Windows rechazar rutas UNC y cualquier forma no-absoluta-con-drive
        if os.name == "nt" and not _WIN_DRIVE_ABS_RE.match(raw):
            print(
                f"Error: la ruta '{raw}' no es una ruta absoluta de Windows valida. "
                "Usa rutas con letra de unidad (ej. C:\\Documentos). "
                "Las rutas UNC (\\\\servidor\\recurso) no son compatibles.",
                file=sys.stderr,
            )
            sys.exit(2)

        p = Path(raw)
        try:
            rp = p.resolve(strict=True)
        except (FileNotFoundError, OSError):
            print(f"Error: la carpeta no existe o no es accesible: {raw}", file=sys.stderr)
            sys.exit(2)
        if not rp.is_dir():
            print(f"Error: la ruta no es una carpeta: {raw}", file=sys.stderr)
            sys.exit(2)
        resolved_dirs.append(rp)

    if not resolved_dirs:
        print(
            "Advertencia: sin --allow-dir el servidor rechazara todas las conversiones. "
            "Reinicia con --allow-dir <carpeta> para habilitar convert_file.",
            file=sys.stderr,
        )

    from app.mcp_server import run_stdio, set_allowed_dirs

    set_allowed_dirs(resolved_dirs)
    run_stdio()


if __name__ == "__main__":
    main()
