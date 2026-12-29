# Arquitectura

ToMarkdown es una app de escritorio de una sola ventana. No hay servidor propio,
ni framework de front, ni proceso aparte: un proceso de Python que abre un
WebView nativo y le expone una clase.

---

## Las piezas

```mermaid
graph TD;
    HTML["index.html + app.js"] -->|"pywebview.api.*"| API["Api"];
    API --> RUNNER["QueueRunner"];
    RUNNER --> CONV["converter"];
    CONV --> MD["markitdown"];
    RUNNER -.->|"run_js"| HTML;
    MAIN["main"] --> API;
    MAIN --> WIN["pywebview.Window"];
    MCP["mcp_server + mcp_main"] --> CONV;
    CLIENT["cliente IA"] -->|"stdio MCP"| MCP;
```

| Módulo | Responsabilidad |
|---|---|
| `app/config.py` | Nombre, versión, tamaños y extensiones. **Fuente única de verdad**: lo leen `main.py`, `api.py`, `build.spec` y `pyproject.toml`. Incluye los límites de seguridad para ZIP (`ZIP_MAX_MEMBERS`, `ZIP_MAX_UNCOMPRESSED_BYTES`, `ZIP_MAX_NESTING_DEPTH`). |
| `app/converter.py` | Único punto que conoce markitdown. Registra `BudgetedZipConverter` en lugar del `ZipConverter` de markitdown, que sigue eligiendo el conversor de cada archivo. Traduce excepciones a mensajes en español. `included_zip_members()` interpreta el resultado de un `.zip` (`## File:`) para reconciliar el estado de cada archivo interno. |
| `app/zip_converter.py` | Convierte archivos ZIP con límites de seguridad: presupuesto compartido de miembros y bytes entre todos los niveles, profundidad de anidamiento configurable. Rechaza sin descomprimir si el tamaño declarado ya excede el límite, y cuenta los bytes reales al leer. |
| `app/queue_runner.py` | Hilo de conversión serial y emisión de eventos. |
| `app/api.py` | Superficie expuesta al JavaScript. Dueña del estado de la cola. |
| `app/settings.py` | Preferencias mínimas en disco (`settings.json`). Hoy: la última carpeta de guardado. |
| `app/clipboard.py` | Lee el portapapeles nativo del SO (`pyobjc` en macOS, `pywin32` en Windows) para pegar archivos con `Cmd+V`/`Ctrl+V`. pywebview no expone esto. |
| `app/mcp_server.py` | Servidor JSON-RPC 2.0: protocolo MCP, herramientas `convert_file` y `list_supported_formats`, seguridad de rutas. |
| `app/mcp_main.py` | Punto de entrada del servidor MCP: argparse, `--allow-dir`, arranque de `run_stdio`. |
| `app/mcp_setup.py` | Textos de la pantalla «Conectar a una IA»: el prompt para un agente, el comando y el JSON. Solo genera texto, no toca la configuración de ningún cliente. |
| `app/main.py` | Crea la ventana, enlaza el arrastre nativo y ofrece `--self-check`. |

> [!IMPORTANT]
> El Markdown convertido **no viaja al front**. Vive en memoria del lado Python,
> indexado por `id`. Un PDF grande convertido puede ser de varios MB de texto y
> el front no lo necesita mientras no exista un preview.

---

## Modelo de hilos

Tres hilos, con reglas claras sobre quién puede hacer qué.

```mermaid
sequenceDiagram
    participant M as Hilo principal (UI)
    participant B as Hilo js_api
    participant Q as Hilo de la cola

    Note over M: Bucle nativo de la ventana
    B->>B: start_conversion()
    B->>Q: lanza el hilo y retorna ya
    loop Un archivo a la vez
        Q->>Q: convert()
        Q-->>M: run_js(onEvent)
    end
    Q-->>M: queue:done
```

| Hilo | Qué corre ahí | Regla |
|---|---|---|
| Principal | El bucle de la ventana | Nunca se le da trabajo pesado: bloquearlo congela la app entera. |
| `js_api` | Cada método de `Api` que llama el front | pywebview los ejecuta en hilos propios. `start_conversion` retorna de inmediato. Dos llamadas simultáneas son seguras: `QueueRunner.start()` protege el check-and-set con un lock propio. |
| Cola | `QueueRunner._run` | Convierte y empuja eventos con `run_js`. Baja `is_running` antes de emitir `queue:done`, así el front puede reiniciar la cola desde su handler. Un `finally` lo baja también si ocurre un error inesperado. |

### Por qué `run_js` y no `evaluate_js`

`evaluate_js` envuelve el código en `eval` y devuelve el resultado; con
`callback` da problemas desde hilos secundarios. `run_js` ejecuta el JavaScript
tal cual y no devuelve nada, que es exactamente lo que hace falta para empujar
un evento desde el hilo de la cola.

### Por qué el arrastre se enlaza en `loaded`

Suscribir los eventos del DOM desde el callable que recibe `webview.start()`
falla: ese corre en un hilo apenas arranca el proceso, antes de que exista el
WebView, y `window.dom` necesita evaluar JavaScript. El síntoma es
`WebViewException: Main window failed to start`.

El enlace va en `window.events.loaded`. pywebview pasa la ventana a los handlers
cuyo parámetro se llame literalmente `window`.

---

## Por qué la conversión es serial

No es una limitación pendiente de resolver, es una decisión:

1. markitdown puede ser **pesado en memoria** con PDFs grandes. Cinco en
   paralelo multiplican el pico.
2. La cola **se lee mejor** avanzando en orden que con cinco barras compitiendo.
3. markitdown **no expone progreso interno**, así que el paralelismo tampoco
   compraría una barra más informativa.

Cada archivo va dentro de su propio `try/except`: uno corrupto se marca en
error con un mensaje legible y la cola sigue con el siguiente.

---

## Estado y su única dirección

```mermaid
stateDiagram-v2
    [*] --> pending: se agrega
    pending --> converting: arranca su turno
    converting --> done: convirtió
    converting --> error: falló
    pending --> cancelled: se canceló la cola
    done --> [*]
    error --> pending: reintento
    cancelled --> pending: reintento
```

El store de Python es el dueño del estado; el front mantiene una copia que se
actualiza **solo** por eventos. En el front, todo vive en un único objeto
`state` y el DOM se deriva de él, nunca al revés.

---

Anterior: [Índice](../index.md) · Siguiente: [Contrato de la API](contrato-api.md) · [Servidor MCP](mcp.md)
