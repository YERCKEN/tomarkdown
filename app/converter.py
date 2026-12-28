"""Envoltorio de markitdown.

Aísla el resto de la app de la librería: expone una sola función `convert` que
devuelve el Markdown o levanta `ConversionError` con un mensaje legible.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from markitdown import (
    FileConversionException,
    MarkItDown,
    MissingDependencyException,
    UnsupportedFormatException,
)

from app.exceptions import ConversionError  # noqa: F401 — re-exportado para los importadores

logger = logging.getLogger(__name__)

#: `BudgetedZipConverter` y el `ZipConverter` original arman cada archivo
#: incluido como una sección `## File: <nombre>`. Formato verificado leyendo
#: el código instalado (`markitdown/converters/_zip_converter.py`).
_ZIP_MEMBER_RE = re.compile(r"^## File: (.+)$", re.MULTILINE)

#: Instancia única. Crear un `MarkItDown` por archivo reconstruye el registro de
#: converters y el modelo de magika en cada llamada.
_markitdown: MarkItDown | None = None


def _engine() -> MarkItDown:
    """Instancia compartida de MarkItDown con BudgetedZipConverter en lugar del original.

    Se reemplaza ZipConverter por BudgetedZipConverter para aplicar límites de
    seguridad. Acepta los mismos tipos que el original y pasa el presupuesto
    compartido a los anidados a través de los kwargs de markitdown.
    """
    global _markitdown
    if _markitdown is None:
        logger.info("🚀 Inicializando MarkItDown (plugins deshabilitados)")

        from markitdown._markitdown import PRIORITY_GENERIC_FILE_FORMAT
        from markitdown.converters._zip_converter import ZipConverter as _ZC

        from app.zip_converter import BudgetedZipConverter

        md = MarkItDown(enable_plugins=False)
        md._converters = [r for r in md._converters if not isinstance(r.converter, _ZC)]
        md.register_converter(
            BudgetedZipConverter(markitdown=md),
            priority=PRIORITY_GENERIC_FILE_FORMAT,
        )
        _markitdown = md
    return _markitdown


def convert(path: str) -> str:
    """Convierte un archivo local a Markdown.

    El routing al conversor correcto (ZIP, XLSX, DOCX, etc.) lo hace markitdown
    via magika. Los ZIPs pasan por BudgetedZipConverter, que aplica límites de
    seguridad. Los formatos de Office, aunque internamente sean ZIPs, los manejan
    sus propios converters de markitdown (prioridad 0.0).

    :param path: Ruta absoluta del archivo a convertir.
    :returns: El Markdown resultante.
    :raises ConversionError: Con un mensaje en español apto para la interfaz.
    """
    from app.zip_converter import _pop_pending_error

    target = Path(path)
    _pop_pending_error()  # limpiar error de posible conversión anterior
    try:
        result = _engine().convert_local(target)
    except ConversionError:
        raise
    except FileNotFoundError:
        raise ConversionError("El archivo ya no está en esa ruta") from None
    except PermissionError:
        raise ConversionError("No hay permiso para leer el archivo") from None
    except IsADirectoryError:
        raise ConversionError("Eso es una carpeta, no un archivo") from None
    except UnsupportedFormatException:
        err = _pop_pending_error()
        if err is not None:
            raise err from None
        raise ConversionError("El convertidor no reconoce este formato") from None
    except MissingDependencyException:
        err = _pop_pending_error()
        if err is not None:
            raise err from None
        ext = target.suffix.lstrip(".").lower() or "este tipo"
        raise ConversionError(f"Falta el componente para leer archivos {ext}") from None
    except FileConversionException:
        err = _pop_pending_error()
        if err is not None:
            raise err from None
        raise ConversionError(
            "No se pudo leer el archivo, puede estar dañado o protegido con contraseña"
        ) from None
    except Exception as exc:  # noqa: BLE001 - la cola no puede caerse por un archivo
        err = _pop_pending_error()
        if err is not None:
            raise err from None
        logger.exception("🔴 Error inesperado convirtiendo %s", target.name)
        raise ConversionError(f"No se pudo convertir el archivo ({type(exc).__name__})") from None

    # Si BudgetedZipConverter detectó un error de límite pero otro converter (ej.
    # PlainTextConverter) "tuvo éxito" después con resultado basura, preferir nuestro error.
    err = _pop_pending_error()
    if err is not None:
        raise err

    # `markdown` es el atributo real desde markitdown 0.1.x; `text_content` quedó
    # como alias suave. Se leen los dos por si cambia el orden de deprecación.
    markdown = getattr(result, "markdown", None)
    if markdown is None:
        markdown = getattr(result, "text_content", None)

    if not markdown:
        raise ConversionError("El archivo se leyó pero no tiene texto que convertir")

    return markdown


def included_zip_members(markdown: str) -> set[str]:
    """Nombres de archivo que sí aparecen en el resultado de un `.zip` convertido.

    `BudgetedZipConverter` y el `ZipConverter` original arman cada archivo
    incluido como una sección `## File: <nombre>`; lo que se omitió por formato
    no soportado o por fallar su propia conversión simplemente no aparece ahí.

    :param markdown: El resultado de convertir un `.zip` con `convert()`.
    :returns: Los nombres (rutas dentro del zip) que sí se incluyeron.
    """
    return {match.group(1).strip() for match in _ZIP_MEMBER_RE.finditer(markdown)}
