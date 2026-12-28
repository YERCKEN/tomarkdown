"""Punto de entrada del servidor MCP de ToMarkdown.

Binario de consola separado (console=True en build.spec), sin GUI, sin
importar pywebview. Habla MCP 2024-11-05 / 2025-03-26 por stdio.

Uso:
    tomarkdown-mcp          # como ejecutable empaquetado
    python -m app.mcp_main  # en desarrollo
"""

from __future__ import annotations


def main() -> None:
    from app.mcp_server import run_stdio

    run_stdio()


if __name__ == "__main__":
    main()
