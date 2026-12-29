"""Clase `Api` expuesta al JavaScript a través del puente `js_api` de pywebview.

Desde el front cada método se llama como `await pywebview.api.nombre_metodo(...)`.
No hay HTTP de por medio: pywebview serializa la llamada y la resuelve como promesa.

El Markdown convertido vive acá, en memoria, indexado por id. **No viaja al front**:
un PDF grande convertido puede ser de varios MB de texto y el front no lo necesita
mientras no haya preview.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import uuid
import zipfile
from pathlib import Path

import webview

from app import clipboard, mcp_setup, settings
from app.config import (
    APP_NAME,
    SUPPORTED_EXTENSIONS,
    __version__,
    file_dialog_filter,
    supported_extensions,
)
from app.queue_runner import QueueRunner

logger = logging.getLogger(__name__)


def _extension(path: str) -> str:
    """Extensión en minúsculas y sin punto. Cadena vacía si no tiene."""
    return Path(path).suffix.lstrip(".").lower()


def _first_path(result) -> str | None:
    """Normaliza lo que devuelve `create_file_dialog` a una sola ruta.

    Según la plataforma y el tipo de diálogo puede llegar `None`, una cadena o
    una secuencia de cadenas.
    """
    if not result:
        return None
    if isinstance(result, str):
        return result
    return str(result[0])


def _all_paths(result) -> list[str]:
    """Normaliza lo que devuelve `create_file_dialog` a una lista de rutas."""
    if not result:
        return []
    if isinstance(result, str):
        return [result]
    return [str(item) for item in result]


def _zip_contents(path: str) -> list[dict] | None:
    """Lista los archivos de un `.zip`, con si cada uno tiene extensión soportada.

    Es un peek liviano con `zipfile` (no convierte nada): permite mostrar el
    árbol y marcar de antemano qué archivos ni se van a intentar, sin esperar
    a que termine la conversión real (que markitdown hace de un solo golpe,
    sin progreso por archivo interno).

    :returns: `None` si el zip no se puede abrir (corrupto, etc.) — la fila
        simplemente no muestra árbol; la conversión se intenta igual y puede
        fallar con su propio mensaje.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            names = [name for name in archive.namelist() if not name.endswith("/")]
    except (zipfile.BadZipFile, OSError):
        return None

    return [
        {
            "path": name,
            "status": "pending" if _extension(name) in SUPPORTED_EXTENSIONS else "unsupported",
        }
        for name in names
    ]


class Api:
    """Superficie que el front puede invocar."""

    def __init__(self) -> None:
        self._window: webview.Window | None = None
        self._entries: dict[str, dict] = {}
        self._markdown: dict[str, str] = {}
        self._known_paths: set[str] = set()
        self._lock = threading.Lock()
        self._runner = QueueRunner(self._entries, self._markdown, self._emit, self._lock)

    # ------------------------------------------------------------------ interno

    def attach(self, window: webview.Window) -> None:
        """Guarda la ventana para poder emitir eventos y abrir diálogos nativos."""
        self._window = window

    def _emit(self, name: str, payload: dict) -> None:
        """Empuja un evento al front.

        Usa `run_js` en vez de `evaluate_js`: no devuelve valor ni usa callback,
        que es justo lo que hace falta para llamarlo desde el hilo de la cola.
        `json.dumps` con escapado ASCII resuelve las comillas y los acentos de los
        nombres de archivo.
        """
        window = self._window
        if window is None:
            return

        message = json.dumps({"event": name, **payload})
        try:
            window.run_js(f"window.toMarkdown.onEvent({message})")
        except Exception:  # noqa: BLE001 - un fallo del puente no puede tumbar la cola
            logger.exception("🔴 No se pudo emitir el evento %s", name)

    def _make_entry(self, path: str) -> dict:
        """Construye un `FileEntry` normalizado a partir de una ruta absoluta."""
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0

        ext = _extension(path)
        return {
            "id": str(uuid.uuid4()),
            "name": os.path.basename(path),
            "path": path,
            "ext": ext,
            "size_bytes": size,
            "status": "pending",
            "error": None,
            "saved_to": None,
            "zip_contents": _zip_contents(path) if ext == "zip" else None,
        }

    def _accept(self, paths: list[str]) -> tuple[list[dict], dict[str, list[str]]]:
        """Filtra rutas y crea las entradas aceptadas.

        :returns: `(aceptadas, rechazadas)`, donde `rechazadas` es
            `{"names": [...], "folders": [...]}`: nombres de archivo con formato
            no soportado y nombres de carpeta soltada. Un duplicado o una ruta
            que ya no existe se descartan sin avisar.
        """
        accepted: list[dict] = []
        names: list[str] = []
        folders: list[str] = []

        with self._lock:
            for raw in paths:
                if not raw:
                    continue

                path = os.path.realpath(os.path.expanduser(str(raw)))
                if not os.path.isfile(path):
                    if os.path.isdir(path):
                        folders.append(os.path.basename(path))
                    continue
                if path in self._known_paths:
                    continue
                if _extension(path) not in SUPPORTED_EXTENSIONS:
                    names.append(os.path.basename(path))
                    continue

                entry = self._make_entry(path)
                self._entries[entry["id"]] = entry
                self._known_paths.add(path)
                accepted.append(entry)

        # Sin duplicados: soltar la misma carpeta (o el mismo .exe) dos veces no
        # tiene que repetir el nombre en el aviso.
        return accepted, {
            "names": list(dict.fromkeys(names)),
            "folders": list(dict.fromkeys(folders)),
        }

    def _emit_rejected(self, rejected: dict[str, list[str]]) -> None:
        """Emite `files:rejected` solo si hay algo que informar."""
        if rejected["names"] or rejected["folders"]:
            self._emit("files:rejected", rejected)

    def on_native_drop(self, event: dict) -> None:
        """Handler del drop nativo de pywebview.

        pywebview inyecta la ruta absoluta real en cada archivo soltado como
        `pywebviewFullPath`; el objeto `File` del DOM no la expone por seguridad
        del navegador. Verificado contra pywebview 6.2.1 (`webview/util.py`).
        """
        transfer = event.get("dataTransfer") or {}
        files = transfer.get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]

        if not paths:
            if files:
                logger.warning(
                    "⚠️ El drop no trajo rutas absolutas, %d archivos ignorados", len(files)
                )
                self._emit("files:rejected", {"names": [f.get("name", "?") for f in files]})
            return

        accepted, rejected = self._accept(paths)
        if accepted:
            self._emit("files:added", {"files": accepted})
        self._emit_rejected(rejected)

    # --------------------------------------------------- selección de archivos

    def get_app_info(self) -> dict:
        """Nombre y versión de la app, para la pantalla «Qué hace ToMarkdown»."""
        return {"name": APP_NAME, "version": __version__}

    def get_mcp_setup(self) -> dict:
        """Textos de la pantalla «Conectar a una IA», sin carpeta elegida."""
        return mcp_setup.build_setup(mcp_setup.bundled_server(), None)

    def pick_mcp_folder(self) -> dict | None:
        """Pide la carpeta que leerá la IA y devuelve los textos con ella.

        :returns: Lo mismo que `get_mcp_setup`, `{"error": str}` si la carpeta no
            sirve, o `None` si el usuario canceló.
        """
        window = self._window
        if window is None:
            return None

        folder = _first_path(window.create_file_dialog(webview.FileDialog.FOLDER))
        if folder is None:
            return None
        problem = mcp_setup.folder_problem(folder)
        if problem:
            return {"error": problem}
        return mcp_setup.build_setup(mcp_setup.bundled_server(), folder)

    def get_supported_extensions(self) -> list[str]:
        """Lista viva de extensiones soportadas, para el filtro visual del front."""
        return supported_extensions()

    def pick_files(self) -> list[dict]:
        """Abre el diálogo nativo con selección múltiple.

        :returns: Las entradas aceptadas, o lista vacía si el usuario canceló.
        """
        window = self._window
        if window is None:
            return []

        result = window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=True,
            file_types=file_dialog_filter(),
        )
        accepted, rejected = self._accept(_all_paths(result))
        self._emit_rejected(rejected)
        return accepted

    def paste_files(self) -> list[dict]:
        """Agrega los archivos copiados en el portapapeles del sistema.

        Lee el portapapeles nativo (`app/clipboard.py`): pywebview no tiene una
        API propia para esto, a diferencia del arrastre.

        :returns: Las entradas aceptadas, o lista vacía si no había archivos.
        """
        accepted, rejected = self._accept(clipboard.files_in_clipboard())
        self._emit_rejected(rejected)
        return accepted

    def clipboard_has_files(self) -> bool:
        """Si el portapapeles tiene archivos copiados ahora mismo.

        Peek barato pensado para sondear seguido desde el front (hint del
        atajo de pegar) sin pagar el costo de resolver rutas en cada chequeo.
        """
        return clipboard.has_files_in_clipboard()

    def add_paths(self, paths: list[str]) -> list[dict]:
        """Agrega rutas absolutas, descartando duplicados y formatos no soportados.

        :returns: Solo las entradas aceptadas.
        """
        accepted, rejected = self._accept(list(paths or []))
        self._emit_rejected(rejected)
        return accepted

    def clear(self) -> list[str]:
        """Vacía la cola. Cancela primero si hay una conversión en curso.

        El runner descarta el resultado del archivo en curso si su entrada ya no
        está en el store cuando termina: la escritura al Markdown y la emisión de
        eventos se hacen bajo el mismo lock que usa clear() para limpiar.

        :returns: Lista vacía, para que el front reinicie su estado.
        """
        self._runner.cancel()
        with self._lock:
            self._entries.clear()
            self._markdown.clear()
            self._known_paths.clear()
        return []

    # -------------------------------------------------------------- conversión

    def start_conversion(self, file_ids: list[str]) -> None:
        """Arranca el hilo de conversión. Retorna de inmediato, no bloquea."""
        self._runner.start(list(file_ids or []))

    def cancel_conversion(self) -> None:
        """Marca la cancelación: el archivo en curso termina, el resto se cancela."""
        self._runner.cancel()

    # ---------------------------------------------------------------- guardado

    def save_one(self, file_id: str) -> str | None:
        """Abre «guardar como» para un archivo convertido.

        :returns: La ruta escrita, o `None` si el usuario canceló.
        """
        window = self._window
        entry = self._entries.get(file_id)
        if window is None or entry is None or entry["status"] != "done":
            return None

        markdown = self._markdown.get(file_id)
        if markdown is None:
            return None

        result = window.create_file_dialog(
            webview.FileDialog.SAVE,
            directory=settings.last_save_dir() or "",
            save_filename=f"{Path(entry['name']).stem}.md",
            file_types=("Markdown (*.md)", "Todos los archivos (*.*)"),
        )
        target = _first_path(result)
        if not target:
            return None

        try:
            Path(target).write_text(_sanitize_for_utf8(markdown), encoding="utf-8")
        except OSError:
            logger.exception("🔴 No se pudo escribir %s", target)
            self._emit("save:error", {"id": file_id, "error": "No se pudo escribir el archivo"})
            return None

        entry["saved_to"] = target
        settings.remember_save_dir(os.path.dirname(target))
        logger.info("✅ Guardado %s", target)
        return target

    def save_all(self, file_ids: list[str]) -> dict:
        """Pide una carpeta y escribe ahí todos los archivos convertidos.

        Si ya existe un `.md` con ese nombre agrega sufijo numérico
        (`informe.md`, `informe-2.md`), así guardar dos veces no pisa nada.

        :returns: `{"folder": str, "written": int, "failed": list[str], "saved": dict[str, str]}`.
            `saved` mapea id a la ruta escrita: el nombre final puede llevar
            sufijo numérico, así que el front no puede deducirlo desde la carpeta.
        """
        window = self._window
        empty = {"folder": "", "written": 0, "failed": [], "saved": {}}
        if window is None:
            return empty

        ids = list(file_ids or []) or list(self._entries)
        ready = [
            fid
            for fid in ids
            if fid in self._entries
            and self._entries[fid]["status"] == "done"
            and fid in self._markdown
        ]
        if not ready:
            return empty

        folder = _first_path(
            window.create_file_dialog(
                webview.FileDialog.FOLDER,
                directory=settings.last_save_dir() or "",
            )
        )
        if not folder:
            return empty

        settings.remember_save_dir(folder)
        destination = Path(folder)
        written = 0
        failed: list[str] = []
        saved: dict[str, str] = {}

        for file_id in ready:
            entry = self._entries[file_id]
            target = _unique_md_path(destination, Path(entry["name"]).stem)
            try:
                target.write_text(_sanitize_for_utf8(self._markdown[file_id]), encoding="utf-8")
            except OSError:
                logger.exception("🔴 No se pudo escribir %s", target)
                failed.append(entry["name"])
                continue

            entry["saved_to"] = str(target)
            saved[file_id] = str(target)
            written += 1

        logger.info("✅ Guardados %d archivos en %s", written, destination)
        return {
            "folder": str(destination),
            "written": written,
            "failed": failed,
            "saved": saved,
        }

    def reveal(self, file_id: str) -> bool:
        """Muestra en el explorador del sistema el `.md` ya guardado.

        La ruta se lee de la entrada del lado Python, que guarda la ruta exacta
        tanto en `save_one` como en `save_all`. El front no la necesita.

        :returns: True si se lanzó el explorador.
        """
        entry = self._entries.get(file_id)
        if entry is None:
            return False

        target = entry.get("saved_to")
        if not target or not os.path.isfile(target):
            self._emit(
                "save:error",
                {"id": file_id, "error": "El archivo guardado ya no está en esa ruta"},
            )
            return False

        # Nunca `shell=True`: los nombres vienen del disco del usuario y traen
        # espacios, comillas y acentos.
        command: str | list[str]
        if sys.platform == "darwin":
            command = ["open", "-R", target]
        elif sys.platform == "win32":
            # `explorer.exe` ignora el switch `/select,` si la ruta le llega
            # entrecomillada entera, que es lo que hace `subprocess` con una
            # lista cuando la ruta tiene un espacio (perfil `C:\Users\Nombre
            # Apellido`, OneDrive, etc.): en ese caso abre la carpeta por
            # defecto en vez de seleccionar el archivo. Como string, con
            # comillas solo alrededor de la ruta, lo entiende. Windows no
            # permite `"` en nombres de archivo, así que la interpolación es
            # segura. `explorer` devuelve código 1 incluso cuando abre bien,
            # por eso el resultado no se chequea en ninguna plataforma.
            command = f'explorer /select,"{os.path.normpath(target)}"'
        else:
            command = ["xdg-open", os.path.dirname(target)]

        try:
            subprocess.run(command, check=False)
        except OSError:
            logger.exception("🔴 No se pudo abrir el explorador en %s", target)
            self._emit(
                "save:error",
                {"id": file_id, "error": "No se pudo abrir el explorador de archivos"},
            )
            return False

        logger.info("🗄️ Revelado %s", target)
        return True


def _unique_md_path(folder: Path, stem: str) -> Path:
    """Devuelve una ruta `.md` libre dentro de `folder`, con sufijo numérico si hace falta."""
    candidate = folder / f"{stem}.md"
    counter = 2
    while candidate.exists():
        candidate = folder / f"{stem}-{counter}.md"
        counter += 1
    return candidate


def _sanitize_for_utf8(text: str) -> str:
    """Reemplaza surrogates sueltos y otros caracteres no codificables en UTF-8.

    markitdown puede producir strings con surrogates sueltos (p. ej. al leer
    metadatos corruptos). `write_text(encoding="utf-8")` lanzaría
    `UnicodeEncodeError`; esta función los sustituye por '?' para garantizar
    que el archivo se escriba siempre.
    """
    return text.encode("utf-8", errors="replace").decode("utf-8")
