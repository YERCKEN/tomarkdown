# MCP: servidor stdio empaquetado

Documento de decisión del spike #31. Registra las medidas y la elección de
diseño. Las tareas siguientes (#32, #33) construyen sobre esto.

---

## Contexto

ToMarkdown podrá exponerse como servidor MCP para que otras IAs conviertan
documentos sin Python ni red. `markitdown-mcp` de Microsoft existe, pero
requiere Python y acepta URLs; el nuestro viene dentro del instalador, es
offline y solo lee rutas locales.

Obstáculo original: `ToMarkdown.exe` es `console=False` (ventana sin consola) y
no puede hablar por stdio. Solución: un segundo ejecutable, `tomarkdown-mcp.exe`,
con `console=True`, sin GUI, sin pywebview.

Protocolo: MCP 2024-11-05 / 2025-03-26, transporte stdio (NDJSON).

---

## Decisiones

### 1. Implementación JSON-RPC: propia (no SDK oficial `mcp`)

**Elegida: implementación mínima propia** (`app/mcp_server.py`).

#### Medidas comparativas (Windows, onefile, spike `list_supported_formats`)

| | Implementación propia | SDK oficial `mcp` 2.4.1 |
|---|---|---|
| **Tamaño exe (onefile)** | 8.2 MB | 49.4 MB |
| **Arranque frío** (hasta responder `initialize`) | 350 ms | 2 914 ms |
| **Arranque caliente** (mediana 3 rep.) | 306 ms | 2 700 ms |
| **RAM RSS** | 8.2 MB | ~30–50 MB est.¹ |
| **Dependencias extras** | ninguna | starlette, uvicorn, pydantic, httpx2, opentelemetry-api, pyjwt[crypto], sse-starlette, anyio (29 paquetes) |

> ¹ RAM del SDK exe no fue medible con el método usado (proceso salía antes del
> check); estimado por tamaño de paquetes.

**Razones para elegir implementación propia:**

- El SDK diseña para HTTP/SSE: bundlea starlette + uvicorn aunque se use solo
  stdio. Eso explica los 6× de tamaño y los ~9× de arranque más lento.
- El protocolo que necesitamos es pequeño: `initialize`, `notifications/initialized`,
  `ping`, `tools/list`, `tools/call`, errores JSON-RPC estándar, EOF. Se implementa
  en < 100 líneas sin dependencias extra.
- Versiones del protocolo cubiertas: `2024-11-05` y `2025-03-26`. Si el cliente
  pide una versión desconocida, se negocia a la preferida del servidor.
- Superficie de seguridad mínima: sin server HTTP, sin JWT, sin OpenTelemetry,
  sin uvicorn. El proceso solo habla JSON por stdin/stdout.
- Mantenimiento acotado: el spec del protocolo JSON-RPC 2.0 es estable. Los
  mensajes MCP usados son un subconjunto fijo. Cuando haya una versión nueva del
  protocolo que añada mensajes nuevos, se agrega en `handle_message`.

**Protocolo cubierto (spec MCP 2024-11-05):**

| Mensaje | Rol | Comportamiento |
|---|---|---|
| `initialize` | request | negocia versión, devuelve capacidades y serverInfo |
| `notifications/initialized` | notification del cliente | no genera respuesta (protocolo lo exige) |
| `ping` | request | devuelve `{}` |
| `tools/list` | request | lista las herramientas |
| `tools/call` | request | invoca una herramienta; error `-32602` si no existe |
| método desconocido | request | error JSON-RPC `-32601` |
| JSON inválido | — | error JSON-RPC `-32700` |
| EOF en stdin | — | el bucle termina limpiamente |

---

### 2. Estrategia de bundle: onedir compartido (Windows)

**Elegida para el instalador: opción B (onedir compartido).**
Para el spike actual: opción A (dos onefile, default del spec) mientras no haya
instalador (#33).

#### Medidas (Windows, spike mínimo sin markitdown en el MCP exe)

| | Opción A: dos onefile | Opción B: onedir compartido |
|---|---|---|
| **Disco (en bruto)** | 82.1 MB | 161.8 MB |
| **Zip portable** | 81.5 MB | 75.6 MB |
| **Arranque frío MCP** | 350 ms | 255 ms |
| **Arranque caliente MCP** (mediana 3 rep.) | 306 ms | 73 ms |
| **RAM RSS MCP** | 8.2 MB | 17.2 MB |
| **Archivos en disco** | 2 archivos | 1 131 archivos |

#### Proyección para #32 (con tool `convert`, MCP también necesita markitdown+onnxruntime)

| | Opción A: dos onefile | Opción B: onedir compartido |
|---|---|---|
| **Zip portable estimado** | ~148 MB | ~77 MB |
| **Ahorro** | — | **~71 MB (~48%)** |

La diferencia se explica: en la opción A cada onefile bundlea Python +
onnxruntime + magika de forma independiente (≈70 MB cada uno). En la opción B
ese payload se guarda una sola vez en el directorio compartido.

**El onefile de Windows se descomprime a `%TEMP%` en cada inicio.** Por eso la
opción B es 4× más rápida en caliente (73 ms vs 306 ms): lee directamente desde
disco sin descomprimir.

**Para el instalador Inno Setup (#33):**
- Usar `BUILD_MCP_MODE=onedir` en la CI de build.
- Inno Setup comprime el onedir como lo haría un zip → el instalador quedará en
  torno a 75–80 MB con el MCP completo (#32), vs ~150 MB con dos onefile.
- El instalador actual (`packaging/windows/installer.iss`) apunta a un único
  onefile; tendrá que actualizarse para instalar la carpeta entera.

**Para el portable (#33):** zip de la carpeta `ToMarkdown/`.

---

## Problemas Windows específicos (resueltos)

### stdout no es UTF-8 por defecto

```python
# En run_stdio(), antes de cualquier lectura o escritura:
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8", newline="\n")
```

- La consola y los pipes de Windows usan CP-1252 por defecto.
- MCP sobre stdio es NDJSON: cada mensaje JSON en una línea, encoding UTF-8.
- `newline="\n"` hace que `print()` escriba `\n` y no `\r\n`. Sin esto, el
  `\r` extra en cada línea corrompería el framing NDJSON del lado del cliente.
- Verificado con `test_integration_no_crlf_in_output`.

### Ruido en stdout de las librerías

Verificado que ninguna de las importaciones del MCP server produce salida en
stdout: `app.config`, `markitdown`, `magika` y `onnxruntime` no imprimen nada
al importarse. El logging de la app va a stderr (ya configurado en
`_setup_logging`). En el `.exe` de Windows (windowed) `sys.stderr is None`, por
eso `_setup_logging` cae a `NullHandler`; el MCP server es de consola, así que
stderr está disponible y los logs llegan a la terminal.

---

## Resultado del spike (cliente real)

Probado con `claude mcp add tomarkdown-mcp-test <exe> --scope local` en el
worktree y verificado con `claude -p`:

```
$ claude -p "Llama a list_supported_formats del servidor tomarkdown-mcp-test"
La herramienta respondió bien. Estos son los primeros 5 de los 17 formatos:
| .csv | CSV |
| .docx | Word |
| .epub | EPUB |
| .htm | HTML |
| .html | HTML |
```

`claude mcp list` informó `✔ Connected`. El servidor fue eliminado después de la
prueba.

---

## Archivos del spike

| Archivo | Rol |
|---|---|
| `app/mcp_server.py` | Implementación JSON-RPC 2.0 (handle_message + run_stdio) |
| `app/mcp_main.py` | Punto de entrada del ejecutable de consola |
| `tests/test_mcp_server.py` | 13 tests (unitarios + integración) |
| `build.spec` | Segundo EXE de consola; `BUILD_MCP_MODE=onefile\|onedir` |

---

## Próximos pasos

| Tarea | Qué hacer |
|---|---|
| **#32** | Tool `convert`: recibe ruta local, devuelve Markdown. Agregar `binaries=binaries`, `datas+=collect_data_files("magika")` y `hiddenimports=[*CONVERTER_IMPORTS, "magika", "onnxruntime"]` al `mcp_analysis` en `build.spec`. Manejar stdout noise si aparece al importar markitdown (no se detectó en el spike, pero verificar). |
| **#33** | Instalador + CI: usar `BUILD_MCP_MODE=onedir` en `build.yml`. Actualizar `packaging/windows/installer.iss` para instalar la carpeta `dist/ToMarkdown/` completa. Agregar el portable como zip de esa carpeta. |
