# ToMarkdown

App de escritorio nativa que convierte documentos a Markdown usando
[microsoft/markitdown](https://github.com/microsoft/markitdown).

Se instala, se abre con doble clic y se usa sin terminal, sin navegador y sin
conexión a internet. Arrastras archivos (o los pegás con `Cmd+V`/`Ctrl+V`), ves
la cola convertirse uno por uno y guardas los `.md` donde quieras.

| Ventana vacía | Conversión terminada |
|---|---|
| ![Ventana de ToMarkdown recién abierta, con la zona de arrastre](docs/images/app-empty-state.png) | ![Cola con todo convertido y el árbol de un `.zip` desplegado](docs/images/queue-done-zip-tree.png) |

> [!NOTE]
> No es un servicio web. No hay backend HTTP propio, ni puertos expuestos hacia
> afuera, ni telemetría. Todo ocurre en tu máquina.

---

## Índice

- [Formatos soportados](#formatos-soportados)
- [Instalación](#instalación)
- [Usar con una IA (servidor MCP)](#usar-con-una-ia-servidor-mcp)
- [Cómo funciona](#cómo-funciona)
- [Desarrollo](#desarrollo)
- [Empaquetado](#empaquetado)
- [Decisiones técnicas](#decisiones-técnicas)
- [Fuera de alcance](#fuera-de-alcance)
- [Changelog](#changelog)
- [Seguridad](SECURITY.md)

Documentación técnica más a fondo en [`docs/`](docs/index.md): la
[arquitectura](docs/arquitectura/overview.md) y el
[contrato de la API](docs/arquitectura/contrato-api.md).

---

## Formatos soportados

| Categoría | Extensiones |
|---|---|
| Documentos | `pdf`, `docx`, `epub` |
| Presentaciones | `pptx` |
| Hojas de cálculo | `xlsx`, `xls` |
| Correo | `msg` |
| Web y datos | `html`, `htm`, `xml`, `json`, `csv` |
| Texto | `txt`, `md`, `markdown` |
| Otros | `ipynb`, `zip` |

La lista viva vive en `SUPPORTED_EXTENSIONS`, dentro de
[`app/config.py`](app/config.py). El front la pide al arrancar, así que agregar
un formato es tocar un solo diccionario.

Un `.zip` termina en un único `.md`. Admite hasta 1.000 archivos, 500 MB
descomprimidos y 3 niveles de zips anidados; un archivo interno cifrado o dañado
se marca con error y el resto se convierte igual.

---

## Instalación

Descarga el archivo de tu plataforma desde la
[página de releases](https://github.com/YERCKEN/tomarkdown/releases). El
**paso a paso con capturas** está en
[Instalar ToMarkdown](docs/guias/instalacion.md).

### macOS

> [!NOTE]
> La versión de macOS queda en **[v0.3.0](https://github.com/YERCKEN/tomarkdown/releases/tag/v0.3.0)**, la última probada en esa
> plataforma. Desde v0.4.0 el desarrollo, las pruebas y los paquetes nuevos son
> solo para Windows.

> [!IMPORTANT]
> El binario es solo para **Mac con Apple Silicon** (M1 o posterior). No hay
> build para Intel.

Monta `ToMarkdown-0.3.0.dmg`, arrastra `ToMarkdown.app` a `Aplicaciones` (el
`.dmg` trae el alias). El `.app` no está firmado, así que la primera vez macOS
lo bloquea: **clic derecho → Abrir → Abrir**, o
`xattr -dr com.apple.quarantine /Applications/ToMarkdown.app`.

### Windows

- **Instalador** (`ToMarkdown-Setup-x.y.z.exe`): instala en Archivos de
  programa, agrega acceso en el menú inicio y un desinstalador.
- **Portable** (`ToMarkdown-x.y.z-portable.zip`): descomprime y ejecuta
  `ToMarkdown\ToMarkdown.exe`, sin instalar nada. El `.exe` necesita la carpeta
  `_internal` a su lado: mueve la carpeta entera, no el archivo suelto.

Al ser un binario sin firmar, SmartScreen avisa la primera vez:
**Más información → Ejecutar de todas formas**.

### Verificar que la instalación quedó completa

El ejecutable acepta `--self-check`: sin abrir la ventana, comprueba que los
componentes de los conversores están en el paquete y convierte una muestra. Sale
con código 0 si todo está bien.

```bash
# macOS
/Applications/ToMarkdown.app/Contents/MacOS/ToMarkdown --self-check

# con tus propios archivos o una carpeta
/Applications/ToMarkdown.app/Contents/MacOS/ToMarkdown --self-check informe.pdf notas.docx
```

En Windows el ejecutable es de tipo ventana y no escribe en consola: ahí solo
cuenta el código de salida, y hay que pedirle a PowerShell que lo espere:

```powershell
(Start-Process "C:\Program Files\ToMarkdown\ToMarkdown.exe" "--self-check" -Wait -PassThru).ExitCode
```

---

## Usar con una IA (servidor MCP)

Desde v0.5.0 (solo Windows), ToMarkdown incluye un servidor MCP
(`tomarkdown-mcp.exe`) que permite a una IA como Claude pedir conversiones
directamente desde la conversación, sin que tengas que abrir la app.

> [!NOTE]
> La conversión ocurre en tu máquina, sin internet. Pero el Markdown resultante
> llega a la IA que lo pidió, que puede estar en la nube.

Lo más fácil es el botón **Conectar a una IA** de la app: copia unas instrucciones,
se las pegas a un agente y él hace la instalación. El paso a paso para Claude Desktop, Claude Code u otro cliente
está en [Conectar ToMarkdown a una IA](docs/guias/mcp.md).

---

## Cómo funciona

Cuatro piezas y un puente. No hay HTTP entre el front y la lógica: pywebview
expone la clase `Api` directamente al JavaScript.

```mermaid
graph TD;
    UI["web/ (HTML + JS)"] -->|"pywebview.api.metodo()"| API["app/api.py<br/>clase Api"];
    API --> RUNNER["app/queue_runner.py<br/>hilo serial"];
    RUNNER --> CONV["app/converter.py"];
    CONV --> MD["markitdown"];
    RUNNER -->|"run_js(onEvent)"| UI;
    API --> DIALOG["Diálogos nativos<br/>abrir / guardar / carpeta"];
```

El flujo completo, desde soltar un archivo hasta guardarlo:

```mermaid
sequenceDiagram
    actor U as Usuario
    participant W as WebView
    participant A as Api
    participant Q as QueueRunner

    U->>W: Suelta archivos
    W->>A: drop con pywebviewFullPath
    A-->>W: files:added
    U->>W: Convertir
    W->>A: start_conversion(ids)
    A->>Q: start (hilo aparte)
    loop Un archivo a la vez
        Q-->>W: item:start
        Q-->>W: item:done / item:error
        Q-->>W: queue:progress
    end
    Q-->>W: queue:done
    U->>A: Guardar todo
    A-->>U: Escribe los .md
```

### Sobre el progreso

markitdown no expone progreso interno de conversión: no hay forma de saber que
un PDF va por el 40%.

- **La barra general es real y determinada**: `convertidos / total`.
- **El archivo activo usa animación indeterminada**: la fila misma se llena con
  un lavado rojo tenue que barre en loop. Nunca un porcentaje falso ni un
  temporizador simulado.

Con `prefers-reduced-motion` activo, el barrido se reemplaza por un punto rojo
fijo.

---

## Desarrollo

Requisitos: [uv](https://docs.astral.sh/uv/), Python 3.12 y Node solo si vas a
tocar el CSS.

### Ejecutar la app

**Desde la terminal:**

1. Instala las dependencias de Python. Una sola vez: crea `.venv/` con todo.

   ```bash
   uv sync --extra dev
   ```

2. Abre la ventana.

   ```bash
   uv run python -m app.main
   ```

Para depurar, `TOMARKDOWN_DEBUG=1` activa las devtools del WebView y sube el log
a nivel `DEBUG`:

```bash
TOMARKDOWN_DEBUG=1 uv run python -m app.main
```

**Desde VSCode:**

1. Acepta la extensión **Python** (`ms-python.python`) que VSCode ofrece al
   abrir el proyecto —la sugiere `.vscode/extensions.json`—.
2. Corre `uv sync --extra dev` una vez. La extensión toma `.venv/` sola como
   intérprete.
3. **F5**. `.vscode/launch.json` trae dos configuraciones: **ToMarkdown** y
   **ToMarkdown (debug WebView)**, esta última con `TOMARKDOWN_DEBUG=1`.

> [!NOTE]
> Corriendo desde el código la app se ejecuta bajo el intérprete de Python, así
> que el Dock y el Finder la muestran como «Python». El icono y el nombre
> propios solo aplican al binario empaquetado: ver
> [Cambiar el icono de la app](docs/guias/cambiar-el-icono.md).

### Front

`web/dist/output.css` y `web/fonts/` **se versionan**, para que empaquetar no
dependa de tener Node instalado. Solo hace falta regenerarlos si tocas el CSS:

```bash
npm install
npm run fonts        # copia los woff2 de @fontsource a web/fonts/
npm run css          # compila Tailwind v4
npm run css:watch    # el anterior, en modo watch
```

### Pruebas

`pytest`, sin GUI, deterministas. Corren en CI antes de empaquetar.

```bash
uv run pytest              # todo
uv run pytest -k queue     # por nombre
```

`tests/` cubre el convertidor (traducción de errores y conversión real formato
por formato, con un PDF roto a propósito), el hilo de la cola (`QueueRunner`:
orden serial, un error que no la detiene, cancelación limpia) y los helpers
puros de `api.py` y `config.py`.

Aparte, el ejecutable acepta `--self-check`: convierte una muestra sin abrir la
ventana. Sirve para verificar un bundle ya empaquetado (ver
[Empaquetado](#empaquetado)).

El detalle —fixtures, cómo correr un solo caso, cómo agregar un test— está en
[Pruebas](docs/guias/pruebas.md).

### Estructura

```
app/
├── config.py        # nombre, versión, tamaños, extensiones. Fuente única.
├── converter.py     # envoltorio de markitdown y traducción de errores
├── zip_converter.py # .zip con límites y fallos aislados por archivo
├── queue_runner.py  # hilo serial y emisión de eventos
├── api.py           # superficie expuesta al JavaScript
├── mcp_server.py    # servidor MCP: protocolo JSON-RPC, herramientas, seguridad
├── mcp_main.py      # punto de entrada del servidor MCP
├── mcp_setup.py     # instrucciones para conectarlo a un cliente
└── main.py          # ventana, arranque y --self-check
tests/               # pytest: un test_<módulo>.py por módulo de app/
web/
├── index.html
├── app.js           # todo el estado en un solo objeto
├── src/input.css    # fuente de Tailwind
├── dist/output.css  # compilado, versionado
└── fonts/           # woff2 self hosted
```

---

## Empaquetado

```bash
uv run pyinstaller --noconfirm build.spec
```

| Plataforma | Modo | Salida |
|---|---|---|
| macOS | one folder dentro de un `.app` | `dist/ToMarkdown.app` |
| Windows | one folder | `dist/ToMarkdown/` (con `ToMarkdown.exe`, `tomarkdown-mcp.exe` y `_internal/`) |

Para reemplazar el icono por defecto de PyInstaller por uno propio, ver
[Cambiar el icono de la app](docs/guias/cambiar-el-icono.md).

Para el release, [`build.yml`](.github/workflows/build.yml) empaqueta la carpeta
`dist/ToMarkdown/` en un instalador de Inno Setup
([`packaging/windows/installer.iss`](packaging/windows/installer.iss))
y en un zip portable. El zip contiene una carpeta `ToMarkdown/` con los dos
ejecutables y `_internal/` al lado; los `.exe` necesitan `_internal/` en la misma
carpeta para funcionar. Se dispara al **mergear a `main`** (`develop` es
integración, `main` producción): el workflow lee `__version__`, y si no existe el
tag lo crea y publica. El paso a paso está en
[Publicar y verificar un release](docs/guias/verificar-el-release.md).

> [!WARNING]
> PyInstaller no hace cross compile. El `.app` solo sale desde macOS y el `.exe`
> solo desde Windows. Desde v0.4.0 `build.yml` solo empaqueta Windows; los
> pasos de macOS se conservan, pero ese runner está fuera de la matriz.

### Sobre el tamaño

El `.app` de macOS pesa unos **161 MB** (73 MB en el `.dmg`). No es margen que se
pueda recortar mucho:

- markitdown depende de `magika` en su núcleo, que trae un modelo ONNX y
  `onnxruntime` para detectar tipos de archivo.
- Los extras `xlsx` y `xls` arrastran `pandas` y `numpy`.

Se instalan extras acotados (`pdf,docx,pptx,xlsx,xls,outlook`) en vez de `[all]`,
que sumaría audio y transcripción, y `build.spec` excluye `tkinter`,
`matplotlib`, notebooks y las librerías de transcripción.

---

## Decisiones técnicas

<details>
<summary><b>Por qué el arrastre funciona con rutas reales</b></summary>

El objeto `File` del DOM no expone la ruta en disco por seguridad del navegador.
pywebview resuelve esto del lado nativo: al suscribirse al evento `drop` desde
Python, cada archivo llega con `pywebviewFullPath`.

```python
window.dom.document.events.drop += DOMEventHandler(api.on_native_drop, True, True)
```

Verificado contra pywebview 6.2.1 (`webview/util.py`). El camino alternativo
—leer los bytes con `FileReader` en JS, escribirlos a un temporal y usar
`convert_stream()`— **no hace falta** y no está implementado.

El `dragover` del documento hace `preventDefault()` tanto en el handler de
Python como en JS: sin eso, el WebView abre el archivo soltado y el usuario se
sale de la aplicación.

</details>

<details>
<summary><b>Por qué la conversión corre en un hilo</b></summary>

En el hilo principal congelaría la ventana entera. El hilo empuja eventos al
front con `window.run_js()`, que ejecuta el JavaScript sin envoltorio `eval` y
no devuelve valor — justo lo que corresponde llamar desde un hilo secundario.

El enlace de los eventos de arrastre se hace en `window.events.loaded` y no en
el callable de `webview.start()`: ese corre apenas arranca el proceso, antes de
que exista el WebView, y `window.dom` necesita evaluar JavaScript.

</details>

<details>
<summary><b>Por qué hay un servidor en 127.0.0.1</b></summary>

pywebview levanta un servidor bottle interno en `127.0.0.1` con un puerto
efímero para servir los archivos locales del front. Es el camino que recomienda
su documentación; cargar por `file://` está explícitamente desaconsejado por las
limitaciones de acceso a recursos locales en WKWebView y WebView2.

Solo escucha en loopback, no acepta conexiones desde fuera de la máquina y la
app sigue funcionando con el wifi apagado. No hay backend propio: ni FastAPI, ni
CORS, ni endpoints. La comunicación entre el front y Python va por el puente
`js_api`, no por HTTP.

</details>

<details>
<summary><b>Por qué la conversión es serial</b></summary>

markitdown puede ser pesado en memoria con PDFs grandes, y la cola se lee mejor
avanzando en orden que con cinco barras compitiendo. Cada archivo va dentro de
su propio `try/except`: uno corrupto se marca en error con un mensaje legible y
la cola sigue.

</details>

<details>
<summary><b>Qué se guarda en disco (y qué no)</b></summary>

Casi nada. La única preferencia que sobrevive al cierre es **la última carpeta
de guardado**: un `settings.json` con un solo valor, en el directorio de
configuración del sistema (`~/Library/Application Support/ToMarkdown` en macOS,
`%LOCALAPPDATA%\ToMarkdown` en Windows). Sirve para que el diálogo de «Guardar»
no arranque siempre de cero.

Es una grieta deliberada en «sin configuración persistente». El límite es
explícito: un archivo, valores planos, toda lectura tolera que no exista o esté
corrupto, y un fallo al escribirlo nunca rompe el guardado del `.md`. Vive en
[`app/settings.py`](app/settings.py).

</details>

<details>
<summary><b>Por qué pegar archivos necesita dependencias nativas por plataforma</b></summary>

pywebview no expone ninguna API de portapapeles (verificado contra
`webview/window.py` de la librería instalada): el truco de `pywebviewFullPath`
que resuelve rutas reales en el arrastre es específico de ese evento y no
aplica a «pegar». Para leer archivos copiados de verdad desde Finder o el
Explorador hace falta hablar con el portapapeles del sistema operativo
directamente, así que `app/clipboard.py` usa `pyobjc` en macOS y `pywin32` en
Windows (`pyproject.toml` las instala condicionadas por plataforma, ninguna
máquina termina con las dos).

Son bindings locales al sistema operativo, sin red de por medio: no rompen
«offline, sin excepción», solo suman peso al bundle empaquetado de cada
plataforma. Cualquier fallo al leer el portapapeles devuelve vacío y se loguea,
nunca rompe la app.

</details>

---

## Fuera de alcance

Anotado a propósito, para no meterlo sin querer:

- Preview del Markdown convertido
- Plugins de markitdown y OCR con LLM
- Conversión de URLs y YouTube
- Historial de conversiones
- Auto update
- Configuración persistente, salvo **un** valor: la última carpeta de guardado
  (ver [Decisiones técnicas](#decisiones-técnicas))

---

## Changelog

El historial de versiones está en [`CHANGELOG.md`](CHANGELOG.md), con formato
[Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). Cada cambio
relevante que entra a `develop` suma una línea en `[Unreleased]`.

---

## Licencia

El código de ToMarkdown está bajo **MIT** (ver [`LICENSE`](LICENSE)). Se puede
usar, modificar, redistribuir y publicar sin pedir permiso.

### Dependencias

[microsoft/markitdown](https://github.com/microsoft/markitdown) y el resto de las
librerías de Python son todas de licencia permisiva (MIT, BSD, Apache-2.0, PSF).
Ninguna obliga a que ToMarkdown sea open source ni impone condiciones a su
distribución, más allá de mantener sus avisos de copyright.

El binario empaquetado **incluye** esas librerías, así que trae un
`THIRD-PARTY-LICENSES.md` con el aviso de cada una. Ese archivo lo genera
`build.spec` al empaquetar (con `scripts/gen_licenses.py`) y no se versiona.

### Assets del front

Van inline en el repo, porque la app tiene que funcionar sin conexión.

| Recurso | Dónde | Licencia |
|---|---|---|
| Iconos de [Lucide](https://lucide.dev) | `web/icons.js` | ISC |
| [Marca de Markdown](https://github.com/dcurtis/markdown-mark) | `web/icons.js`, `assets/icon.svg` | CC0 1.0 |
| [Inter](https://rsms.me/inter/), [Space Grotesk](https://fonts.floriankarsten.com/space-grotesk), [JetBrains Mono](https://www.jetbrains.com/lp/mono/) | `web/fonts/` | SIL OFL 1.1 |
