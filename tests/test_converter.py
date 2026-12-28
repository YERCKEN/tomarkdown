"""Pruebas de `app.converter`: conversión real por formato y traducción de errores."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
import zlib

import pytest
from markitdown import (
    FileConversionException,
    MarkItDown,
    MissingDependencyException,
    UnsupportedFormatException,
)

from app import config as app_config
from app import converter
from app.converter import ConversionError, convert, included_zip_members

# ----------------------------------------------------------- conversión real

TEXT_SAMPLES = {
    "txt": "Primera línea\nSegunda con acentos: ñ á é\n",
    "md": "# Título\n\nUn párrafo con **negrita**.\n",
    "csv": "nombre,cantidad\nlápiz,3\ncuaderno,7\n",
    "json": json.dumps({"nombre": "ToMarkdown", "versión": 1}, ensure_ascii=False),
    "html": "<html><body><h1>Encabezado</h1><p>Texto <b>marcado</b>.</p></body></html>",
    "xml": "<root><item>uno</item><item>dos</item></root>",
}


@pytest.mark.parametrize("ext", sorted(TEXT_SAMPLES))
def test_formato_de_texto_convierte(ext, tmp_path):
    sample = tmp_path / f"muestra.{ext}"
    sample.write_text(TEXT_SAMPLES[ext], encoding="utf-8")

    assert convert(str(sample)).strip()


def test_ipynb_convierte(tmp_path):
    notebook = {
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": ["# Cuaderno\n"]},
            {
                "cell_type": "code",
                "metadata": {},
                "execution_count": 1,
                "outputs": [],
                "source": ["print('hola')\n"],
            },
        ],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    sample = tmp_path / "análisis.ipynb"
    sample.write_text(json.dumps(notebook), encoding="utf-8")

    assert "Cuaderno" in convert(str(sample))


def test_xlsx_convierte(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["producto", "stock"])
    sheet.append(["cuaderno", 12])
    sample = tmp_path / "inventario.xlsx"
    book.save(sample)

    assert "cuaderno" in convert(str(sample))


def test_pptx_convierte(tmp_path):
    pptx = pytest.importorskip("pptx")

    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[0])
    slide.shapes.title.text = "Diapositiva de prueba"
    sample = tmp_path / "presentación.pptx"
    deck.save(sample)

    assert "Diapositiva de prueba" in convert(str(sample))


def test_pdf_valido_convierte(tmp_path, make_pdf):
    sample = tmp_path / "informe.pdf"
    sample.write_bytes(make_pdf("Informe anual de prueba"))

    assert "Informe anual" in convert(str(sample))


def test_pdf_truncado_da_conversion_error(tmp_path, make_pdf):
    data = make_pdf("Informe anual de prueba")
    sample = tmp_path / "roto.pdf"
    sample.write_bytes(data[: len(data) // 2])

    with pytest.raises(ConversionError):
        convert(str(sample))


# ------------------------------------------------------ traducción de errores


class _FailingEngine:
    """Motor falso cuyo `convert_local` siempre levanta la excepción dada."""

    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    def convert_local(self, target):  # noqa: ARG002 - firma de MarkItDown
        raise self._exc


@pytest.mark.parametrize(
    "exc, fragmento",
    [
        (FileNotFoundError(), "ya no está"),
        (PermissionError(), "permiso"),
        (IsADirectoryError(), "carpeta"),
        (UnsupportedFormatException(), "no reconoce"),
        (MissingDependencyException(), "Falta el componente"),
        (FileConversionException(), "dañado"),
    ],
)
def test_traduce_las_excepciones_conocidas(monkeypatch, exc, fragmento):
    monkeypatch.setattr(converter, "_engine", lambda: _FailingEngine(exc))

    with pytest.raises(ConversionError) as err:
        convert("/x/archivo.pdf")

    assert fragmento in str(err.value)


def test_error_inesperado_se_traduce_con_el_tipo(monkeypatch):
    monkeypatch.setattr(converter, "_engine", lambda: _FailingEngine(RuntimeError("boom")))

    with pytest.raises(ConversionError, match="RuntimeError"):
        convert("/x/archivo.pdf")


def test_resultado_sin_texto_da_error(monkeypatch):
    class _EmptyResult:
        markdown = ""
        text_content = ""

    class _EmptyEngine:
        def convert_local(self, target):  # noqa: ARG002 - firma de MarkItDown
            return _EmptyResult()

    monkeypatch.setattr(converter, "_engine", lambda: _EmptyEngine())

    with pytest.raises(ConversionError, match="no tiene texto"):
        convert("/x/vacío.txt")


# ------------------------------------------------------------ included_zip_members


def test_included_zip_members_con_varias_secciones():
    markdown = (
        "Content from the zip file `informe.zip`:\n\n"
        "## File: docs/readme.txt\n\ncontenido\n\n"
        "## File: data/informe.csv\n\na,b,c\n"
    )

    assert included_zip_members(markdown) == {"docs/readme.txt", "data/informe.csv"}


def test_included_zip_members_sin_secciones():
    assert included_zip_members("Content from the zip file `vacío.zip`:\n\n") == set()


# ------------------------------------------------------------ validación de .zip


def test_zip_demasiados_archivos_da_error(monkeypatch, make_zip):
    """Rechaza un zip con más archivos que ZIP_MAX_MEMBERS."""
    monkeypatch.setattr(app_config, "ZIP_MAX_MEMBERS", 2)

    z = make_zip({"a.txt": b"uno", "b.txt": b"dos", "c.txt": b"tres"})

    with pytest.raises(ConversionError, match="límite"):
        convert(str(z))


def test_zip_tamano_excede_limite_da_error(monkeypatch, make_zip):
    """Rechaza un zip cuyo contenido descomprimido supera ZIP_MAX_UNCOMPRESSED_BYTES."""
    monkeypatch.setattr(app_config, "ZIP_MAX_UNCOMPRESSED_BYTES", 50)

    z = make_zip({"contenido.txt": b"x" * 51})

    with pytest.raises(ConversionError, match="límite"):
        convert(str(z))


def test_zip_bomb_rechazado(monkeypatch, make_zip):
    """Un zip muy comprimido que se expande mucho se rechaza contando bytes reales."""
    monkeypatch.setattr(app_config, "ZIP_MAX_UNCOMPRESSED_BYTES", 100)

    # 1 KB de ceros: muy compresible; comprimido ocupa ~20 bytes
    z = make_zip({"bomb.txt": b"\x00" * 1000})

    with pytest.raises(ConversionError, match="límite"):
        convert(str(z))


def test_zip_anidado_valido_convierte(make_zip):
    """Un ZIP con un nivel de anidamiento se convierte sin error."""
    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w") as iz:
        iz.writestr("readme.txt", "Contenido del readme")

    outer = make_zip({"docs/inner.zip": inner_buf.getvalue(), "main.txt": b"principal"})
    result = convert(str(outer))

    members = included_zip_members(result)
    assert "docs/inner.zip" in members
    assert "main.txt" in members
    assert "readme.txt" in result  # contenido del zip anidado aparece en el Markdown


def test_zip_profundidad_excedida_da_error(monkeypatch, make_zip):
    """Rechaza un zip que supera ZIP_MAX_NESTING_DEPTH."""
    monkeypatch.setattr(app_config, "ZIP_MAX_NESTING_DEPTH", 0)

    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w") as iz:
        iz.writestr("archivo.txt", "contenido")

    z = make_zip({"inner.zip": inner_buf.getvalue()})

    with pytest.raises(ConversionError, match="anidamiento"):
        convert(str(z))


def test_zip_bomb_dentro_de_anidado(monkeypatch, make_zip):
    """Una bomba ZIP dentro de un ZIP anidado se rechaza por el presupuesto compartido."""
    monkeypatch.setattr(app_config, "ZIP_MAX_UNCOMPRESSED_BYTES", 500)

    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w", zipfile.ZIP_DEFLATED) as iz:
        iz.writestr("bomb.txt", b"\x00" * 600)  # 600 B descomprimidos > límite de 500 B

    outer = make_zip({"inner.zip": inner_buf.getvalue()})

    with pytest.raises(ConversionError, match="límite"):
        convert(str(outer))


def test_zip_membro_con_extension_falsa_detectado_como_zip(monkeypatch, make_zip):
    """Un miembro ZIP con extensión falsa dentro de otro ZIP se detecta como anidado."""
    monkeypatch.setattr(app_config, "ZIP_MAX_NESTING_DEPTH", 0)

    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w") as iz:
        iz.writestr("x.txt", "data")

    # Miembro nombrado .bin que ES un ZIP
    outer = make_zip({"disfrazado.bin": inner_buf.getvalue()})

    with pytest.raises(ConversionError, match="anidamiento"):
        convert(str(outer))


def test_presupuesto_compartido_entre_niveles(monkeypatch, make_zip):
    """El presupuesto de miembros se comparte entre el ZIP raíz y los anidados."""
    monkeypatch.setattr(app_config, "ZIP_MAX_MEMBERS", 4)

    # ZIP interno con 3 archivos
    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w") as iz:
        iz.writestr("x.txt", "a")
        iz.writestr("y.txt", "b")
        iz.writestr("z.txt", "c")

    # ZIP externo con inner.zip + 2 archivos = 3 miembros
    # Presupuesto 4: 3 del externo → quedan 1; 3 del interno → 1-3 = -2 → error
    outer = make_zip({"inner.zip": inner_buf.getvalue(), "a.txt": b"a", "b.txt": b"b"})

    with pytest.raises(ConversionError, match="límite"):
        convert(str(outer))


# -------------------------------------------------------- integridad de la API de markitdown


def test_markitdown_zip_api_es_accesible():
    """Verifica las APIs internas de markitdown que usa _engine().

    Si falla, BudgetedZipConverter no reemplazará al ZipConverter original
    y los límites de tamaño dejarán de aplicarse en silencio.
    """
    from markitdown import MarkItDown
    from markitdown._markitdown import PRIORITY_GENERIC_FILE_FORMAT
    from markitdown.converters._zip_converter import ZipConverter

    md = MarkItDown(enable_plugins=False)

    assert isinstance(md._converters, list), (
        "MarkItDown._converters debe ser una lista; "
        "si esto falla, _engine() no puede reemplazar ZipConverter"
    )
    assert any(isinstance(r.converter, ZipConverter) for r in md._converters), (
        "ZipConverter debe estar registrado en _converters; "
        "si esto falla, _engine() no puede reemplazarlo"
    )
    assert isinstance(PRIORITY_GENERIC_FILE_FORMAT, (int, float)), (
        "PRIORITY_GENERIC_FILE_FORMAT debe ser numérico"
    )


# ------------------------------------- paridad con MarkItDown sin modificar


def _markitdown_sin_modificar():
    """MarkItDown sin el BudgetedZipConverter: referencia para comparar salida."""
    from markitdown import MarkItDown

    return MarkItDown(enable_plugins=False)


def test_xlsx_suelta_identica_sin_modificar(tmp_path):
    """Un xlsx suelta da la misma salida que MarkItDown(enable_plugins=False) sin modificar."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Datos"
    ws.append(["Producto", "Precio"])
    ws.append(["Lápiz", 1.5])
    ws.append(["Cuaderno", 3.0])
    path = tmp_path / "hoja.xlsx"
    wb.save(path)

    expected = _markitdown_sin_modificar().convert_local(path).markdown
    actual = convert(str(path))
    assert actual == expected


def test_xlsx_dentro_de_zip_identico_sin_modificar(tmp_path, make_zip):
    """Un xlsx dentro de un .zip da la misma salida que MarkItDown sin modificar.

    La primera línea difiere intencionalmente: ToMarkdown escribe solo el nombre
    del archivo; markitdown original escribe la ruta local completa.
    """
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Col1", "Col2"])
    ws.append(["a", 1])
    xlsx_buf = __import__("io").BytesIO()
    wb.save(xlsx_buf)
    xlsx_bytes = xlsx_buf.getvalue()

    outer = make_zip({"informe.xlsx": xlsx_bytes, "notas.txt": b"texto plano"})

    expected = _markitdown_sin_modificar().convert_local(outer).markdown
    actual = convert(str(outer))
    # Saltar la primera línea: ToMarkdown escribe solo el nombre, el original escribe la ruta.
    assert actual.split("\n", 1)[1] == expected.split("\n", 1)[1]


def test_txt_que_empieza_por_pk_no_es_un_zip(tmp_path):
    archivo = tmp_path / "claves.txt"
    archivo.write_text("PKI: infraestructura de clave pública\n", encoding="utf-8")
    assert "infraestructura" in convert(str(archivo))


def test_zip_danado_dentro_de_un_zip_no_tumba_el_resto(tmp_path):
    archivo = tmp_path / "mixto.zip"
    with zipfile.ZipFile(archivo, "w") as z:
        z.writestr("roto.zip", b"PK\x03\x04 esto no es un zip")
        z.writestr("nota.txt", "contenido sano")
    assert "contenido sano" in convert(str(archivo))


def test_zip_se_rechaza_por_tamano_declarado_sin_descomprimir(tmp_path, monkeypatch):
    archivo = tmp_path / "bomba.zip"
    with zipfile.ZipFile(archivo, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("ceros.txt", b"0" * 5000)
    monkeypatch.setattr("app.config.ZIP_MAX_UNCOMPRESSED_BYTES", 1000)
    monkeypatch.setattr(
        "app.zip_converter._read_member", lambda *_: pytest.fail("no debe descomprimir")
    )
    with pytest.raises(ConversionError, match="supera el límite"):
        convert(str(archivo))


def test_docx_danado_no_se_convierte_como_zip(tmp_path):
    archivo = tmp_path / "danado.docx"
    archivo.write_bytes(b"PK\x03\x04" + bytes(range(256)) * 8)
    with pytest.raises(ConversionError, match="dañado o protegido"):
        convert(str(archivo))


def test_zip_renombrado_a_txt_no_se_descomprime(tmp_path, make_zip, monkeypatch):
    """Igual que en markitdown: manda la extensión y se lee como texto. Nunca se expande."""
    archivo = tmp_path / "disfrazado.txt"
    archivo.write_bytes(make_zip({"a.txt": b"0" * 5000}).read_bytes())
    monkeypatch.setattr("app.config.ZIP_MAX_UNCOMPRESSED_BYTES", 1000)
    try:
        assert "0" * 5000 not in convert(str(archivo))
    except ConversionError:
        pass  # rechazarlo también vale


# ---------------------------------------------- aislamiento de miembros ilegibles


@pytest.mark.parametrize(
    "exc",
    [
        pytest.param(zlib.error("CRC check failed"), id="zlib_error"),
        pytest.param(EOFError("unexpected end of data"), id="eoferror"),
        pytest.param(NotImplementedError("compression method not supported"), id="notimplemented"),
        pytest.param(zipfile.BadZipFile("bad local file header"), id="badzipfile"),
    ],
)
def test_zip_miembro_ilegible_no_tumba_el_zip(monkeypatch, make_zip, exc):
    """Un miembro ilegible se omite sin tumbar el zip; el sano queda en el markdown."""
    # Zip creado antes del monkeypatch; writestr llama a open(mode='w')
    z = make_zip({"sano.txt": b"hello world", "corrupto.txt": b"bad data"})

    original_open = zipfile.ZipFile.open

    def _falla_en_corrupto(self, name_or_info, *args, **kwargs):
        nombre = (
            name_or_info.filename
            if isinstance(name_or_info, zipfile.ZipInfo)
            else str(name_or_info)
        )
        if nombre == "corrupto.txt":
            raise exc
        return original_open(self, name_or_info, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", _falla_en_corrupto)

    result = convert(str(z))
    members = included_zip_members(result)
    assert "sano.txt" in members
    assert "corrupto.txt" not in members


def test_zip_sin_ningún_miembro_convertible_lanza_error(monkeypatch, make_zip):
    """Un ZIP donde ningún miembro se puede leer lanza ConversionError con mensaje claro."""
    z = make_zip({"a.txt": b"uno", "b.txt": b"dos"})

    def _falla_siempre(self, name_or_info, *args, **kwargs):  # noqa: ARG001
        raise zlib.error("simulated read error")

    monkeypatch.setattr(zipfile.ZipFile, "open", _falla_siempre)

    with pytest.raises(ConversionError, match="ningún archivo"):
        convert(str(z))


def test_zip_vacío_lanza_error(tmp_path):
    """Un ZIP vacío (sin archivos) lanza ConversionError con mensaje claro."""
    archivo = tmp_path / "vacío.zip"
    with zipfile.ZipFile(archivo, "w"):
        pass  # sin miembros

    with pytest.raises(ConversionError, match="ningún archivo"):
        convert(str(archivo))


def test_zip_anidado_vacío_lanza_error_si_no_hay_otros_miembros(make_zip):
    """Un ZIP cuyo único miembro es un ZIP anidado vacío lanza ConversionError."""
    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w"):
        pass  # zip interno vacío

    outer = make_zip({"inner.zip": inner_buf.getvalue()})

    with pytest.raises(ConversionError, match="ningún archivo"):
        convert(str(outer))


def test_zip_anidado_sin_convertibles_no_tumba_externo_con_otros_miembros(make_zip):
    """Un ZIP anidado sin nada convertible se excluye; el miembro sano del externo queda."""
    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w"):
        pass  # zip interno vacío

    outer = make_zip({"inner.zip": inner_buf.getvalue(), "externo.txt": b"contenido externo"})
    result = convert(str(outer))
    members = included_zip_members(result)
    assert "externo.txt" in members
    assert "inner.zip" not in members  # el anidado falló, no queda entre los convertidos


# ----------------------------------------------------------------


def test_todos_los_formatos_dan_lo_mismo_que_markitdown_sin_modificar(tmp_path):
    """Office y EPUB son ZIPs por dentro: ninguno debe caer en nuestro conversor de ZIP."""
    muestras = tmp_path / "muestras"
    subprocess.run(
        [sys.executable, "scripts/gen_selfcheck_samples.py", str(muestras)],
        check=True,
        capture_output=True,
    )
    with zipfile.ZipFile(muestras / "libro.epub", "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr(
            "META-INF/container.xml",
            '<container><rootfiles><rootfile full-path="c.opf"/></rootfiles></container>',
        )
        z.writestr(
            "c.opf",
            '<package><metadata/><manifest><item id="a" href="a.xhtml" '
            'media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="a"/></spine></package>',
        )
        z.writestr("a.xhtml", "<html><body><h1>Capítulo</h1><p>Texto</p></body></html>")
    archivos = sorted(muestras.iterdir())
    assert {"docx", "xlsx", "pptx", "epub"} <= {a.suffix[1:] for a in archivos}

    todo = tmp_path / "todo.zip"
    with zipfile.ZipFile(todo, "w") as z:
        for archivo in archivos:
            z.write(archivo, archivo.name)

    original = MarkItDown(enable_plugins=False)
    assert "Capítulo" in convert(str(muestras / "libro.epub"))
    for archivo in archivos:
        actual = convert(str(archivo))
        esperado = original.convert_local(archivo).markdown
        if archivo.suffix.lower() == ".zip":
            # La primera línea difiere intencionalmente: ToMarkdown escribe solo el
            # nombre del archivo; markitdown original escribe la ruta local completa.
            assert actual.split("\n", 1)[1] == esperado.split("\n", 1)[1], archivo.name
        else:
            assert actual == esperado, archivo.name

    # La primera línea lleva el nombre del zip, que ToMarkdown puede escribir distinto.
    esperado = original.convert_local(todo).markdown.split("\n", 1)[1]
    assert convert(str(todo)).split("\n", 1)[1] == esperado


# ------------------------------------------------- encabezado no expone ruta local


def test_zip_encabezado_muestra_solo_nombre_de_archivo(tmp_path):
    """El encabezado del md de un .zip muestra el nombre del archivo, no la ruta local."""
    carpeta = tmp_path / "usuario" / "documentos"
    carpeta.mkdir(parents=True)
    archivo = carpeta / "informe.zip"
    with zipfile.ZipFile(archivo, "w") as zf:
        zf.writestr("nota.txt", "contenido")

    result = convert(str(archivo))
    primera_linea = result.split("\n")[0]

    assert "informe.zip" in primera_linea
    # La ruta local no debe aparecer en el encabezado
    assert "usuario" not in primera_linea
    assert "documentos" not in primera_linea


def test_zip_anidado_encabezado_muestra_solo_nombre_miembro(tmp_path):
    """El encabezado del zip anidado usa el nombre del miembro, no su ruta interna."""
    archivo = tmp_path / "externo.zip"
    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w") as iz:
        iz.writestr("dato.txt", "texto")

    with zipfile.ZipFile(archivo, "w") as zf:
        zf.writestr("carpeta/interno.zip", inner_buf.getvalue())

    result = convert(str(archivo))
    # El encabezado del zip anidado debe mostrar "interno.zip", no "carpeta/interno.zip"
    assert "Content from the zip file `interno.zip`" in result
