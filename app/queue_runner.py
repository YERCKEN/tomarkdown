"""Hilo de conversión serial y emisión de eventos hacia el front.

La conversión corre en un `threading.Thread` porque hacerlo en el hilo principal
congelaría la ventana entera. Se procesa un archivo a la vez: markitdown puede
ser pesado en memoria con PDFs grandes, y la cola tiene que avanzar en orden.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from app.converter import ConversionError, convert, included_zip_members

logger = logging.getLogger(__name__)

#: Firma del emisor de eventos que inyecta `Api`: (nombre, payload) -> None
Emitter = Callable[[str, dict], None]


class QueueRunner:
    """Recorre la cola en segundo plano y reporta el avance por eventos."""

    def __init__(
        self,
        entries: dict[str, dict],
        markdown: dict[str, str],
        emit: Emitter,
        lock: threading.Lock | None = None,
    ) -> None:
        """
        :param entries: Store de `FileEntry` indexado por id, compartido con `Api`.
        :param markdown: Store del Markdown convertido, indexado por id.
        :param emit: Función que empuja un evento al front.
        :param lock: Lock compartido con `Api` para hacer atómica la comprobación
            «¿sigue la entrada en el store?» y la escritura del Markdown. Si se
            omite se crea uno propio (útil en tests que no necesitan compartirlo).
        """
        self._entries = entries
        self._markdown = markdown
        self._emit = emit
        self._lock = lock if lock is not None else threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        # _start_lock hace atómico el check-and-set de _queue_active en start():
        # pywebview lanza cada método de Api en su propio hilo y dos
        # start_conversion() concurrentes no deben crear dos colas.
        self._start_lock = threading.Lock()
        # Se activa al arrancar el hilo; se desactiva justo antes de emitir
        # queue:done para que is_running sea False en ese instante y un
        # start_conversion() inmediato (p. ej. desde el handler JS de queue:done)
        # no quede ignorado. También se baja en finally para recuperarse de
        # excepciones inesperadas.
        self._queue_active = threading.Event()

    @property
    def is_running(self) -> bool:
        """Indica si hay una cola en curso."""
        return self._queue_active.is_set()

    def start(self, file_ids: list[str]) -> None:
        """Arranca la conversión y retorna de inmediato.

        :param file_ids: Ids a procesar, en el orden en que se mostrarán.
        """
        with self._start_lock:
            if self.is_running:
                logger.warning("⚠️ Se pidió arrancar la cola con otra ya en curso")
                return

            pending = [
                fid
                for fid in file_ids
                if fid in self._entries and self._entries[fid]["status"] != "done"
            ]
            if not pending:
                return

            self._cancel.clear()
            self._queue_active.set()
            self._thread = threading.Thread(
                target=self._run, args=(pending,), name="tomarkdown-queue", daemon=True
            )
            try:
                self._thread.start()
            except RuntimeError:
                # El SO no dio un hilo: sin esto la cola quedaría «en curso» para siempre.
                self._queue_active.clear()
                raise

    def join(self, timeout: float | None = None) -> None:
        """Espera a que termine la cola en curso. No hace nada si no hay ninguna."""
        if self._thread is not None:
            self._thread.join(timeout)

    def cancel(self) -> None:
        """Marca la bandera de cancelación.

        El archivo en curso termina; los pendientes pasan a `cancelled`.
        """
        if self.is_running:
            logger.info("⚠️ Cancelación solicitada, la cola se detiene tras el archivo actual")
            self._cancel.set()

    def _run(self, file_ids: list[str]) -> None:
        """Bucle serial de conversión. Corre en el hilo secundario."""
        my_thread = threading.current_thread()
        total = len(file_ids)
        done = failed = cancelled = 0
        self._emit("queue:start", {"total": total})

        try:
            for index, file_id in enumerate(file_ids):
                entry = self._entries.get(file_id)
                if entry is None:
                    continue

                if self._cancel.is_set():
                    cancelled += len(file_ids) - index
                    for remaining in file_ids[index:]:
                        if remaining in self._entries:
                            self._entries[remaining]["status"] = "cancelled"
                            self._entries[remaining]["error"] = None
                    break

                # Reintentar un zip que falló: sus miembros internos quedaron en
                # "error" pero la reconciliación solo actualiza los "pending".
                if entry.get("zip_contents"):
                    for member in entry["zip_contents"]:
                        if member["status"] == "error":
                            member["status"] = "pending"

                entry["status"] = "converting"
                entry["error"] = None
                self._emit("item:start", {"id": file_id})

                try:
                    markdown = convert(entry["path"])
                except ConversionError as exc:
                    with self._lock:
                        if file_id not in self._entries:
                            # La entrada fue borrada por clear() mientras se convertía;
                            # descartamos el resultado y no emitimos eventos.
                            continue
                        failed += 1
                        entry["status"] = "error"
                        entry["error"] = str(exc)
                        self._markdown.pop(file_id, None)
                        # El zip entero falló: lo que seguía pendiente no se llegó a
                        # intentar, pero para el usuario el resultado es el mismo.
                        for member in entry.get("zip_contents") or []:
                            if member["status"] == "pending":
                                member["status"] = "error"
                    logger.warning("⚠️ %s: %s", entry["name"], exc)
                    self._emit(
                        "item:error",
                        {
                            "id": file_id,
                            "error": str(exc),
                            "zip_contents": entry.get("zip_contents"),
                        },
                    )
                else:
                    with self._lock:
                        if file_id not in self._entries:
                            # La entrada fue borrada por clear() mientras se convertía;
                            # descartamos el resultado y no emitimos eventos.
                            continue
                        done += 1
                        entry["status"] = "done"
                        entry["error"] = None
                        self._markdown[file_id] = markdown
                        if entry.get("zip_contents"):
                            included = included_zip_members(markdown)
                            for member in entry["zip_contents"]:
                                if member["status"] == "pending":
                                    member["status"] = (
                                        "done" if member["path"] in included else "error"
                                    )
                    logger.info("✅ %s convertido (%d caracteres)", entry["name"], len(markdown))
                    self._emit(
                        "item:done",
                        {
                            "id": file_id,
                            "chars": len(markdown),
                            "zip_contents": entry.get("zip_contents"),
                        },
                    )

                # `completed` acá es "procesados" (convertidos + fallidos), que es lo
                # que hace avanzar la barra general hasta el final.
                self._emit("queue:progress", {"completed": done + failed, "total": total})

            self._queue_active.clear()
            self._emit(
                "queue:done",
                {"completed": done, "failed": failed, "cancelled": cancelled},
            )
        finally:
            # Red de seguridad: si _run() lanzó antes de llegar al clear() normal,
            # bajamos el flag aquí. Si ya se bajó y una cola nueva arrancó desde
            # queue:done (self._thread apunta al nuevo hilo), no lo tocamos.
            if self._thread is my_thread:
                self._queue_active.clear()
