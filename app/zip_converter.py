"""Conversión de archivos ZIP con límites de seguridad.

BudgetedZipConverter reemplaza al ZipConverter de markitdown: se registra con
la misma prioridad y acepta los mismos tipos. Se pasa el
presupuesto compartido (miembros y bytes) entre niveles de anidamiento a través
de los kwargs de markitdown (_zip_budget, _zip_depth), de modo que markitdown
sigue controlando el routing para todos los formatos.
"""

from __future__ import annotations

import io
import logging
import os
import threading
import zipfile
from typing import TYPE_CHECKING, Any, BinaryIO

from markitdown import FileConversionException, UnsupportedFormatException
from markitdown._base_converter import DocumentConverter, DocumentConverterResult
from markitdown._stream_info import StreamInfo

from app import config as _config
from app.exceptions import ConversionError

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from markitdown import MarkItDown

_ZIP_CHUNK = 64 * 1024  # 64 KB por lectura

# Tipos aceptados (mismos que el ZipConverter original)
_ACCEPTED_MIME_TYPE_PREFIXES = ["application/zip"]
_ACCEPTED_FILE_EXTENSIONS = [".zip"]

# Error pendiente para propagarlo a través del sistema de excepciones de markitdown.
# markitdown envuelve todas las excepciones de converters en FileConversionException,
# así que se guarda el ConversionError aquí y se relanza desde convert().
_thread = threading.local()


def _store_pending_error(err: ConversionError) -> None:
    _thread.pending_error = err


def _peek_pending_error() -> ConversionError | None:
    """Lee el error pendiente sin borrarlo."""
    return getattr(_thread, "pending_error", None)


def _pop_pending_error() -> ConversionError | None:
    """Lee y borra el error pendiente."""
    err = getattr(_thread, "pending_error", None)
    _thread.pending_error = None
    return err


class _Budget:
    """Presupuesto compartido de miembros y bytes entre todos los niveles del ZIP."""

    __slots__ = ("members_left", "bytes_left")

    def __init__(self) -> None:
        self.members_left = _config.ZIP_MAX_MEMBERS
        self.bytes_left = _config.ZIP_MAX_UNCOMPRESSED_BYTES


def _size_limit_error() -> ConversionError:
    limit_mb = _config.ZIP_MAX_UNCOMPRESSED_BYTES // (1024 * 1024)
    return ConversionError(f"El ZIP supera el límite de {limit_mb} MB descomprimido")


def _read_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo, budget: _Budget) -> io.BytesIO | None:
    """Lee un miembro en trozos contando contra el presupuesto.

    Returns:
        BytesIO seekado a 0, o None si el miembro no se pudo leer.

    Raises:
        ConversionError: si el presupuesto de bytes se supera.
    """
    buf = io.BytesIO()
    try:
        with zf.open(info) as f:
            while chunk := f.read(_ZIP_CHUNK):
                budget.bytes_left -= len(chunk)
                if budget.bytes_left < 0:
                    raise _size_limit_error()
                buf.write(chunk)
        buf.seek(0)
        return buf
    except ConversionError:
        raise  # límite de presupuesto → propagar para tumbar el zip entero
    except Exception as exc:
        # RuntimeError (cifrado), zlib.error (CRC roto), EOFError (truncado),
        # BadZipFile, etc.: aislar el fallo a este miembro.
        logger.warning("⚠️ %s: no se pudo leer (%s)", info.filename, exc)
        return None


class BudgetedZipConverter(DocumentConverter):
    """Convierte ZIPs con límites de seguridad.

    Reemplaza al ZipConverter de markitdown. Acepta los mismos tipos (extensión
    .zip o MIME application/zip, que markitdown deduce también del contenido).
    No amplía el criterio a propósito: un .txt que empieza por «PK» o un .docx
    dañado no son un ZIP para el usuario.

    Los formatos de Office (docx, xlsx, pptx, epub) que internamente son ZIPs
    se tratan por sus propios converters de markitdown (prioridad 0.0), que
    corren antes de este (prioridad 10.0), así que nunca llegan aquí.

    El presupuesto compartido (_Budget) y la profundidad (_zip_depth) viajan a
    través de los kwargs de markitdown para que los ZIPs anidados compartan el
    mismo presupuesto sin estado global.
    """

    def __init__(self, *, markitdown: MarkItDown) -> None:
        super().__init__()
        self._markitdown = markitdown

    def accepts(
        self,
        file_stream: BinaryIO,
        stream_info: StreamInfo,
        **kwargs: Any,
    ) -> bool:
        mimetype = (stream_info.mimetype or "").lower()
        extension = (stream_info.extension or "").lower()

        # Mismo criterio que ZipConverter: extensión o MIME
        if extension in _ACCEPTED_FILE_EXTENSIONS:
            return True

        for prefix in _ACCEPTED_MIME_TYPE_PREFIXES:
            if mimetype.startswith(prefix):
                return True

        return False

    def convert(
        self,
        file_stream: BinaryIO,
        stream_info: StreamInfo,
        **kwargs: Any,
    ) -> DocumentConverterResult:
        budget: _Budget | None = kwargs.get("_zip_budget")
        depth: int | None = kwargs.get("_zip_depth")
        is_top_level = budget is None  # True solo en la primera llamada, no en anidados

        if budget is None:
            # Llamada de primer nivel: crear presupuesto nuevo
            budget = _Budget()
            depth = _config.ZIP_MAX_NESTING_DEPTH
        elif depth is None:
            depth = 0  # _zip_budget pasado pero no _zip_depth: sin anidamiento extra

        # Profundidad negativa: este ZIP excede el límite de anidamiento
        if depth < 0:
            err = ConversionError(
                f"El ZIP supera el límite de {_config.ZIP_MAX_NESTING_DEPTH} "
                f"nivel(es) de anidamiento"
            )
            _store_pending_error(err)
            raise err

        raw_hint = stream_info.url or stream_info.local_path or stream_info.filename or ""
        # Usar solo el nombre del archivo para no exponer la ruta local del usuario.
        name_hint = os.path.basename(raw_hint) or raw_hint
        md_content = f"Content from the zip file `{name_hint}`:\n\n"

        included = 0

        try:
            zf_obj = zipfile.ZipFile(file_stream)
        except zipfile.BadZipFile:
            # Sin error pendiente: un ZIP dañado dentro de otro no es un límite
            # excedido, y no debe tumbar al que lo contiene.
            raise ConversionError("El archivo ZIP está dañado o no es un ZIP válido") from None

        with zf_obj as zf:
            members = [i for i in zf.infolist() if not i.is_dir()]

            budget.members_left -= len(members)
            if budget.members_left < 0:
                err = ConversionError(
                    f"El ZIP supera el límite de {_config.ZIP_MAX_MEMBERS:,} archivos en total"
                )
                _store_pending_error(err)
                raise err

            # Rechazo inmediato por el tamaño declarado, sin descomprimir nada. El
            # conteo real de `_read_member` sigue mandando si la cabecera miente.
            if sum(i.file_size for i in members) > budget.bytes_left:
                err = _size_limit_error()
                _store_pending_error(err)
                raise err

            for member in members:
                try:
                    buf = _read_member(zf, member, budget)
                except ConversionError as e:
                    _store_pending_error(e)
                    raise

                if buf is None:
                    # El miembro no se pudo leer (cifrado, CRC roto, etc.): saltarlo
                    continue

                ext = os.path.splitext(member.filename)[1]
                basename = os.path.basename(member.filename)
                member_info = StreamInfo(extension=ext, filename=basename)

                # Pasa el presupuesto y la profundidad como kwargs; los converters
                # especializados (XlsxConverter, etc.) los ignoran, y
                # BudgetedZipConverter los usa para los anidados.
                try:
                    result = self._markitdown.convert_stream(
                        buf,
                        stream_info=member_info,
                        _zip_budget=budget,
                        _zip_depth=depth - 1,
                    )
                except (UnsupportedFormatException, FileConversionException):
                    # Si hay un ConversionError pendiente (límite de presupuesto/profundidad),
                    # relanzarlo para que suba a través de markitdown hasta convert().
                    err = _peek_pending_error()
                    if err is not None:
                        raise err from None
                    continue

                if result is not None:
                    included += 1
                    md_content += f"## File: {member.filename}\n\n"
                    md_content += result.markdown + "\n\n"

        if not included:
            err = ConversionError("No se pudo convertir ningún archivo del ZIP")
            if is_top_level:
                # Solo almacenar si es el ZIP raíz: así llega al usuario con el mensaje
                # exacto. Para ZIPs anidados no se almacena, de modo que el ZIP externo
                # lo trata como un fallo de miembro y continúa con los demás.
                _store_pending_error(err)
            raise err

        return DocumentConverterResult(markdown=md_content.strip())
