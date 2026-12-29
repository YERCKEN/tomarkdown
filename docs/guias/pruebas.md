# Pruebas

La lógica se prueba con **`pytest`**; el binario empaquetado, con el flag
**`--self-check`** del ejecutable. Ambos corren en CI antes de publicar un
release.

```mermaid
graph TD;
    PT["pytest · tests/"] --> CONV["converter<br/>(errores + formatos reales)"];
    PT --> QR["queue_runner<br/>(orden, error, cancelación)"];
    PT --> HELP["helpers de api / config / main"];
    SELF["--self-check<br/>(sobre el binario)"] --> IMP["importa CONVERTER_IMPORTS"];
    SELF --> SAMPLES["convierte una muestra<br/>de cada formato"];
    CI["CI"] --> PT;
    CI --> SELF;
```

Los tests son deterministas: generan sus propios datos en un `tmp_path` y no
tocan la red ni la ventana.

---

## Correr los tests

| Comando | Qué hace |
|---|---|
| `uv run pytest` | Toda la suíte |
| `uv run pytest -v` | Una línea por test |
| `uv run pytest tests/test_queue_runner.py` | Un archivo |
| `uv run pytest tests/test_queue_runner.py::test_cancelacion` | Un solo test |
| `uv run pytest -k cancel` | Todos los que tengan `cancel` en el nombre |
| `uv run pytest -x` | Frena en el primer fallo |
| `uv run pytest --lf` | Solo los que fallaron la última vez |

Un test **pasa** si termina sin lanzar excepción; **falla** si un `assert` da
falso o algo revienta. No hace falta registrar ni devolver nada.

---

## Estructura de `tests/`

Un `test_<módulo>.py` por módulo de `app/`, más `conftest.py` con los fixtures
compartidos. Sin `__init__.py` (pytest los descubre por nombre).

| Archivo | Cubre |
|---|---|
| `test_converter.py` | Conversión real formato por formato (texto, `ipynb`, `xlsx`, `pptx`, PDF), un PDF roto que debe dar `ConversionError`, la traducción de cada excepción de markitdown a su mensaje en español, `included_zip_members()` y la validación de ZIP: cantidad de archivos, tamaño descomprimido (zip bomb), profundidad de anidamiento, presupuesto compartido entre niveles, y que todos los formatos (sueltos y dentro de un `.zip`) den la misma salida que markitdown sin modificar. |
| `test_queue_runner.py` | `QueueRunner`: procesa en orden y un archivo con error no detiene la cola; cancelar deja terminar el archivo en curso y marca el resto `cancelled`; no reprocesa lo que ya estaba `done`; reconcilia `zip_contents` tanto si el zip termina bien (algunos miembros faltan en el resultado) como si falla entero. |
| `test_api.py` | Helpers puros (`_extension`, `_first_path`, `_all_paths`, `_unique_md_path`) y la superficie que necesita ventana: `on_native_drop` (agrega entradas, rechaza formatos, descarta duplicados, lista `zip_contents` de un zip armado con `make_zip`), `paste_files`/`clipboard_has_files` (con `app.api.clipboard` monkeypatcheado), el ciclo `pending → converting → done\|error` de `start_conversion`, y `save_all` (nombres únicos, cancelar el diálogo no escribe nada). |
| `test_config.py` | `supported_extensions()` y `file_dialog_filter()`. |
| `test_settings.py` | `app.settings`: dónde vive `settings.json` por plataforma, ida y vuelta de `save`/`load`, JSON corrupto → `{}`, escribir que falla no lanza, y `last_save_dir` que ignora una carpeta que ya no existe. |
| `test_clipboard.py` | `app.clipboard`: dispatch por `sys.platform` (macOS, Windows, otra) monkeypatcheando las funciones internas; en el runner donde la librería nativa real está instalada, que un fallo de `AppKit`/`pywin32` se atrapa y no propaga. |
| `test_main.py` | `_expand_paths` (carpeta → archivos ordenados) y `_self_check` (ok con una carpeta de muestras, falla con un archivo roto o una carpeta vacía); que cada nombre de `CONVERTER_IMPORTS` importe. |
| `test_bump_version.py` | Núcleo puro de `scripts/bump_version.py`: parseo de `__version__`, los tres saltos de SemVer y el reemplazo de una sola línea. |

### Fixtures (`conftest.py`)

| Fixture | Da |
|---|---|
| `make_pdf` | La función `minimal_pdf` de `scripts/gen_selfcheck_samples.py`: `(texto) -> bytes` con un PDF válido mínimo, sin depender de una librería de PDF. |
| `make_zip` | Una función `(archivos) -> Path` que arma un `.zip` en `tmp_path` (`{nombre: bytes}` por cada entrada). |
| `make_entries` | Una función `(n) -> dict` con `n` entradas de cola sintéticas ya normalizadas. |
| `fake_window` | Una `FakeWindow`: ventana de pywebview de mentira con `run_js` (parsea los `onEvent` y los apila en `.events`) y `create_file_dialog` (devuelve `.dialog_result`, registra las llamadas). Para probar `Api` sin abrir nada. |
| `run_queue` | Arranca `QueueRunner` con un `convert` falso (parchea `app.queue_runner.convert` con `monkeypatch`), recoge los eventos y permite un callback `during` entre el `start` y el `join` — así la cancelación se prueba en un punto exacto. |

Los builtin de pytest que más se usan acá: `tmp_path` (carpeta temporal por
test, se borra sola), `monkeypatch` (reemplaza algo y lo deshace al terminar),
`pytest.raises` (afirma que algo levanta una excepción), `pytest.importorskip`
(salta el test si falta una dependencia opcional).

---

## Agregar un test

Regla del proyecto: **toda funcionalidad nueva lleva test** (ver
[`CLAUDE.md`](../../CLAUDE.md)).

1. Abrí (o creá) `tests/test_<módulo>.py` para el módulo de `app/` que tocaste.
2. Escribí una función `def test_...():` con un nombre que describa el contrato,
   no el mecanismo.
3. Preparás el escenario, ejecutás, y `assert` sobre el resultado.
4. Si estás arreglando un bug: **primero** el test que reproduce el fallo (tiene
   que quedar en rojo), después el arreglo.
5. `uv run pytest` antes de commitear.

Ejemplo mínimo:

```python
def test_extension_ignora_mayusculas():
    from app.api import _extension

    assert _extension("/x/INFORME.PDF") == "pdf"
```

---

## `--self-check`

```bash
uv run python -m app.main --self-check
# o, sobre un bundle ya construido (Windows onedir):
./dist/ToMarkdown/ToMarkdown.exe --self-check [archivo | carpeta ...]
```

Sin abrir la ventana, hace dos cosas:

1. **Importa** cada módulo de `CONVERTER_IMPORTS` (`app/config.py`), que son los
   que `build.spec` declara como `hiddenimports` porque los converters de
   markitdown los cargan dentro de un `try/except`. Cubre `.msg` / `olefile`,
   que no se puede generar como muestra.
2. **Convierte** archivos. Sin argumentos, una muestra de texto interna (que ya
   ejercita la carga del modelo ONNX de `magika`). Con una carpeta, cada archivo
   que tenga dentro.

Su valor está en el **binario empaquetado**: todo esto funciona siempre en
desarrollo y es lo que se rompe en un bundle mal armado.
`scripts/gen_selfcheck_samples.py <carpeta>` arma una muestra mínima de cada
formato pesado (`pdf`, `docx`, `xlsx`, `xls`, `pptx`, …); CI genera esa carpeta
y corre `--self-check` del binario contra ella.

En Windows el ejecutable es de tipo ventana y no escribe en consola: ahí solo
cuenta el código de salida. Con una llamada directa PowerShell puede no esperarlo,
y `$LASTEXITCODE` queda sin valor; hay que usar `-Wait`:

```powershell
(Start-Process dist\ToMarkdown\ToMarkdown.exe "--self-check" -Wait -PassThru).ExitCode
```

---

## En CI

> [!NOTE]
> Las pruebas corren **solo en Windows** desde v0.4.0. El código sigue siendo
> multiplataforma, pero macOS no se verifica (queda en v0.3.0).

[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) corre `uv run pytest`
en cada push a `develop`/`main` y en cada pull request: un test roto queda en
rojo antes de mergear.

[`.github/workflows/build.yml`](../../.github/workflows/build.yml) corre al
mergear a `main` (y a mano con `workflow_dispatch`), en `windows-latest`:

1. `uv run pytest` — antes de empaquetar.
2. `pyinstaller --noconfirm build.spec`.
3. `--self-check` del binario recién construido contra la carpeta de muestras
   que arma `scripts/gen_selfcheck_samples.py`.

Si cualquiera falla, no se publica el release.

---

Anterior: [Cambiar el icono de la app](cambiar-el-icono.md) · Siguiente: [Publicar y verificar un release](verificar-el-release.md)
