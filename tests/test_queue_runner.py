"""Pruebas de `app.queue_runner.QueueRunner`: orden, aislamiento de errores y cancelación."""

from __future__ import annotations

import threading

import pytest

from app.converter import ConversionError
from app.queue_runner import QueueRunner


def _zip_entry(zip_contents):
    return {
        "id-0": {
            "id": "id-0",
            "name": "muestra.zip",
            "path": "/tmp/muestra.zip",
            "ext": "zip",
            "size_bytes": 100,
            "status": "pending",
            "error": None,
            "saved_to": None,
            "zip_contents": zip_contents,
        }
    }


def test_procesa_en_orden_y_aisla_errores(make_entries, run_queue):
    entries = make_entries(4)
    order: list[str] = []

    def fake_convert(path: str) -> str:
        order.append(path)
        if path.endswith("archivo-2.pdf"):
            raise ConversionError("No se pudo leer el archivo")
        return "# contenido\n"

    _runner, events, markdown = run_queue(entries, fake_convert)

    assert order == [f"/tmp/archivo-{i}.pdf" for i in range(4)]

    statuses = [entries[f"id-{i}"]["status"] for i in range(4)]
    assert statuses == ["done", "done", "error", "done"]

    assert len(markdown) == 3
    assert entries["id-2"]["error"] == "No se pudo leer el archivo"

    progress = [e["completed"] for e in events if e["event"] == "queue:progress"]
    assert progress == [1, 2, 3, 4]

    assert events[-1] == {
        "event": "queue:done",
        "completed": 3,
        "failed": 1,
        "cancelled": 0,
    }


def test_cancelacion(make_entries, run_queue):
    entries = make_entries(5)
    started = threading.Event()
    release = threading.Event()

    def fake_convert(path: str) -> str:
        if path.endswith("archivo-0.pdf"):
            started.set()
            release.wait(timeout=10)
        return "# contenido\n"

    def cancel_midway(runner):
        started.wait(timeout=10)
        runner.cancel()
        release.set()

    runner, events, _ = run_queue(entries, fake_convert, during=cancel_midway)

    assert entries["id-0"]["status"] == "done"
    assert [entries[f"id-{i}"]["status"] for i in range(1, 5)] == ["cancelled"] * 4
    assert events[-1] == {
        "event": "queue:done",
        "completed": 1,
        "failed": 0,
        "cancelled": 4,
    }
    assert not runner.is_running


def test_no_reconvierte_lo_ya_hecho(make_entries, run_queue):
    entries = make_entries(3)
    entries["id-1"]["status"] = "done"
    seen: list[str] = []

    def fake_convert(path: str) -> str:
        seen.append(path)
        return "# contenido\n"

    _runner, events, _markdown = run_queue(entries, fake_convert)

    assert "/tmp/archivo-1.pdf" not in seen
    assert events[0] == {"event": "queue:start", "total": 2}


# ------------------------------------------------------- reconciliar zip_contents


def test_reconcilia_zip_contents_con_exito(run_queue):
    entries = _zip_entry(
        [
            {"path": "notas.txt", "status": "pending"},
            {"path": "foto.png", "status": "unsupported"},
            {"path": "roto.pdf", "status": "pending"},
        ]
    )

    def fake_convert(_path: str) -> str:
        return "## File: notas.txt\n\ncontenido\n"

    run_queue(entries, fake_convert)

    contents = {m["path"]: m["status"] for m in entries["id-0"]["zip_contents"]}
    assert contents == {"notas.txt": "done", "foto.png": "unsupported", "roto.pdf": "error"}


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_error_inesperado_en_run_baja_el_flag(monkeypatch):
    """Un RuntimeError no atrapado en _run() deja is_running en False al terminar el hilo."""
    from app.queue_runner import QueueRunner

    entries = {
        "id-0": {
            "id": "id-0",
            "name": "a.pdf",
            "path": "/tmp/a.pdf",
            "ext": "pdf",
            "size_bytes": 100,
            "status": "pending",
            "error": None,
            "saved_to": None,
        }
    }
    markdown: dict = {}

    # RuntimeError no es ConversionError: se escapa del try/except de _run()
    def boom(_path: str) -> str:
        raise RuntimeError("bug inesperado")

    monkeypatch.setattr("app.queue_runner.convert", boom)

    runner = QueueRunner(entries, markdown, lambda *_: None)
    runner.start(["id-0"])
    runner.join(timeout=10)

    assert not runner.is_running


def test_reintentar_zip_fallido_resetea_zip_contents(run_queue):
    """Al reintentar un zip que falló, sus miembros internos vuelven a pending."""
    entries = _zip_entry(
        [
            {"path": "notas.txt", "status": "pending"},
            {"path": "foto.png", "status": "unsupported"},
        ]
    )

    intentos = [0]

    def fake_convert(_path: str) -> str:
        intentos[0] += 1
        if intentos[0] == 1:
            raise ConversionError("fallo temporal")
        return "## File: notas.txt\n\ncontenido\n"

    # Primera conversión: falla → zip_contents pasan a error
    run_queue(entries, fake_convert)
    assert entries["id-0"]["status"] == "error"
    contents_tras_error = {m["path"]: m["status"] for m in entries["id-0"]["zip_contents"]}
    assert contents_tras_error == {"notas.txt": "error", "foto.png": "unsupported"}

    # Preparar reintento: volver entry a pending (como haría la API al reintentar)
    entries["id-0"]["status"] = "pending"

    # Segunda conversión: el runner tiene que resetear zip_contents a pending antes de reconciliar
    run_queue(entries, fake_convert)

    contents_tras_exito = {m["path"]: m["status"] for m in entries["id-0"]["zip_contents"]}
    assert contents_tras_exito == {"notas.txt": "done", "foto.png": "unsupported"}


def test_is_running_es_false_al_emitir_queue_done(monkeypatch):
    """is_running debe ser False cuando queue:done se emite para permitir reinicio inmediato."""
    from app.queue_runner import QueueRunner

    entries = {
        "id-0": {
            "id": "id-0",
            "name": "a.pdf",
            "path": "/tmp/a.pdf",
            "ext": "pdf",
            "size_bytes": 100,
            "status": "pending",
            "error": None,
            "saved_to": None,
        }
    }
    markdown: dict = {}
    is_running_on_done: list = [None]
    runner_ref: list = [None]

    def emit(name: str, payload: dict) -> None:
        if name == "queue:done":
            is_running_on_done[0] = runner_ref[0].is_running

    monkeypatch.setattr("app.queue_runner.convert", lambda _: "# ok\n")
    runner = QueueRunner(entries, markdown, emit)
    runner_ref[0] = runner
    runner.start(["id-0"])
    runner.join(timeout=10)

    assert is_running_on_done[0] is False, "is_running debería ser False cuando queue:done se emite"


def test_reconcilia_zip_contents_si_falla_el_zip_entero(run_queue):
    entries = _zip_entry(
        [
            {"path": "notas.txt", "status": "pending"},
            {"path": "foto.png", "status": "unsupported"},
        ]
    )

    def fake_convert(_path: str) -> str:
        raise ConversionError("no se pudo leer el archivo")

    run_queue(entries, fake_convert)

    contents = {m["path"]: m["status"] for m in entries["id-0"]["zip_contents"]}
    # El no-soportado sigue así: nunca se intentó, no falló.
    assert contents == {"notas.txt": "error", "foto.png": "unsupported"}


def test_fallo_al_crear_el_hilo_no_bloquea_la_cola(make_entries, monkeypatch):
    entries = make_entries(1)
    runner = QueueRunner(entries, {}, lambda *_: None)

    def sin_hilos(_self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr("app.queue_runner.threading.Thread.start", sin_hilos)
    with pytest.raises(RuntimeError):
        runner.start(list(entries))

    assert not runner.is_running
