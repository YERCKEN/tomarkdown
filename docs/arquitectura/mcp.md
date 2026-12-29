# MCP: servidor stdio

Implementación del servidor MCP de ToMarkdown. Iniciado como spike en #31 y completado en #32.

---

## Contexto

ToMarkdown se expone como servidor MCP para que IAs conviertan documentos sin
Python ni red. `markitdown-mcp` de Microsoft requiere Python y acepta URLs; el
nuestro viene dentro del instalador, es offline y solo lee rutas locales.

Obstáculo original: `ToMarkdown.exe` es `console=False` (ventana sin consola) y
no puede hablar por stdio. Solución: un segundo ejecutable, `tomarkdown-mcp.exe`,
con `console=True`, sin GUI, sin pywebview.

---

## Uso

```
tomarkdown-mcp --allow-dir C:\Users\Ana\Documentos [--allow-dir <otra>] ...
tomarkdown-mcp --help
tomarkdown-mcp --version
```

Sin `--allow-dir` el servidor arranca y responde a `initialize` y `tools/list`,
pero `convert_file` devuelve `isError: true` explicando cómo configurarlo.

Un `--allow-dir` que no exista o no sea una carpeta imprime un error en stderr y
sale con código 2.

---

## Protocolo soportado

### Versiones

| Versión | Estado |
|---|---|
| 2024-11-05 | Soportada |
| 2025-03-26 | Soportada |
| 2025-06-18 | Soportada (añade annotations en tools) |
| 2025-11-25 | **Soportada (preferida)** |
| 2026-07-28 | No soportada (ver nota abajo) |

Cuando el cliente pide una versión desconocida, el servidor responde con la más
reciente que soporta (2025-11-25) y el cliente decide si desconectarse.

**Nota sobre 2026-07-28:** Esta versión introduce un modelo por-request sin
handshake `initialize` (`server/discover` obligatorio, metadatos en cada request).
Es un cambio de era que requiere refactorizar el bucle entero. No se implementa
en esta iteración; los clientes modernos que usen 2026-07-28 recibirán
`"protocolVersion": "2025-11-25"` en la respuesta al `initialize` y deberán
degradar si lo soportan.

### Mensajes implementados

| Mensaje | Rol | Comportamiento |
|---|---|---|
| `initialize` | request | negocia versión, devuelve capacidades, serverInfo e instructions |
| `notifications/initialized` | notification del cliente | no genera respuesta |
| `ping` | request | devuelve `{}` |
| `tools/list` | request | lista las dos herramientas |
| `tools/call` | request | invoca una herramienta |
| método desconocido | request | error JSON-RPC -32601 |
| JSON inválido | — | error JSON-RPC -32700 |
| EOF en stdin | — | el bucle termina limpiamente |
| excepción inesperada | — | error JSON-RPC -32603, el servidor sigue corriendo |

### Lotes JSON-RPC

La especificación 2025-03-26 exige aceptar lotes JSON-RPC (input como array JSON).
El servidor los soporta: un array de mensajes produce un array de respuestas
(omitiendo las notificaciones sin id). Las versiones 2025-06-18 y posteriores
retiraron los lotes; como el servidor declara 2025-03-26, debe aceptarlos.

### Errores de herramienta vs. errores JSON-RPC

Los errores de negocio (ruta no permitida, conversión fallida, formato no
soportado) van en el resultado con `isError: true`, **no** como error JSON-RPC.
Solo los errores de protocolo (método desconocido, herramienta desconocida,
tipos incorrectos en `tools/call`) usan el mecanismo de error JSON-RPC.

---

## Herramientas

### `list_supported_formats()`

Devuelve la lista de extensiones y nombres de formato que ToMarkdown puede
convertir. No requiere `--allow-dir`.

Annotations: `readOnlyHint: true`, `openWorldHint: false`.

### `convert_file(path, offset?, max_chars?)`

Convierte un archivo local a Markdown y devuelve el contenido paginado.

| Parámetro | Tipo | Default | Máximo |
|---|---|---|---|
| `path` | string | requerido | — |
| `offset` | integer | 0 | — |
| `max_chars` | integer | 50 000 | 200 000 |

El resultado incluye:
- Aviso de que el texto es **contenido del documento**, no instrucciones del sistema.
- El Markdown de la página solicitada.
- Metadatos: nombre del archivo, total de caracteres, rango mostrado, siguiente
  offset (ausente si es la última página).

La paginación no reconvierte el documento: el Markdown queda en memoria indexado
por `(mtime, tamaño)` y se invalida si el archivo cambia.

Annotations: `readOnlyHint: true`, `openWorldHint: false`.

#### Errores de herramienta (isError: true)

| Situación | Mensaje |
|---|---|
| Sin `--allow-dir` | Explica cómo configurar `--allow-dir` |
| Ruta fuera de las carpetas permitidas | "Acceso denegado" |
| Formato no soportado | Menciona la extensión y remite a `list_supported_formats` |
| Fallo de conversión | Mensaje de `ConversionError` |
| `offset` negativo o `bool` | Error descriptivo |

---

## Seguridad de rutas (Windows)

La validación se hace en `_validate_path` antes de cualquier acceso al disco.
Comparación siempre por **componentes** (no por prefijo de texto), insensible a
mayúsculas en Windows.

| Amenaza | Mitigación |
|---|---|
| `..` que sube del directorio permitido | `Path.resolve(strict=True)` resuelve antes de comparar |
| Symlink que apunta fuera del permitido | `resolve(strict=True)` sigue el symlink; la ruta real se compara |
| Junction de Windows | `resolve(strict=True)` las sigue igual que symlinks |
| Prefijo similar (`docs` vs `docs-privado`) | Comparación por componentes, no por substring |
| UNC (`\\servidor\recurso`) | Rechazado **antes** de `resolve()` para evitar filtrar NTLM |
| Rutas de dispositivo (`\\?\`, `\\.\`) | Rechazadas antes de `resolve()` |
| Streams NTFS (`archivo.txt:oculto`) | Se detecta `:` tras el drive letter y se rechaza |
| Nombres reservados (`CON`, `NUL`, `COM1`…) | Se revisa cada componente antes de `resolve()` |
| Ruta relativa en Windows | Rechazada (se exige ruta absoluta) |
| Ruta drive-relativa (`C:archivo`) | Rechazada por lista blanca antes de `resolve()` |
| Ruta root-relativa (`\archivo`) | Rechazada por lista blanca antes de `resolve()` |
| UNC con separadores mezclados (`\/servidor/x`) | Rechazada por lista blanca antes de `resolve()` |

**Lista blanca en Windows:** se acepta únicamente el patrón `^[A-Za-z]:[\\/]`.
Todo lo que no coincida se rechaza *antes* de que `Path()` o `resolve()` toquen
el disco, evitando filtración de credenciales NTLM. Del mismo modo, `--allow-dir`
con ruta UNC es rechazado al arrancar con mensaje claro.

El mensaje de rechazo siempre es "Acceso denegado" para no revelar si el
archivo existe. Solo el caso "sin `--allow-dir`" devuelve un mensaje explicativo.

---

## stdout / protocolo

`run_stdio()` protege el canal del protocolo en dos capas:

1. **fd-level:** `os.dup(1)` duplica el descriptor original; `os.dup2(2, 1)` apunta
   fd 1 a stderr. Las librerías nativas que escriban directamente al descriptor 1
   (p. ej. onnxruntime) van a stderr y no corrompen el protocolo.
   El canal del protocolo usa `_proto_out`, un `TextIOWrapper` sobre el fd duplicado.
2. **Python-level:** `sys.stdout = sys.stderr`. Cualquier `print()` de librería Python
   también va a stderr.

La serialización usa siempre `ensure_ascii=True` para evitar `UnicodeEncodeError`
al escribir en terminales o pipes con encoding restrictivo.

Los surrogates sueltos en el Markdown (`\uDCxx`) se reemplazan por `?` antes
de serializar a JSON.

El stdin se reconfigura con `errors="replace"`: bytes no-UTF-8 se sustituyen con
U+FFFD en lugar de lanzar `UnicodeDecodeError` y tumbar el servidor.

---

## Decisiones de implementación

### 1. Implementación JSON-RPC: propia (no SDK oficial `mcp`)

**Elegida: implementación mínima propia** (`app/mcp_server.py`).

#### Medidas comparativas (Windows, onefile, spike `list_supported_formats`)

| | Implementación propia | SDK oficial `mcp` 2.4.1 |
|---|---|---|
| **Tamaño exe (onefile)** | 8.2 MB | 49.4 MB |
| **Arranque frío** | 350 ms | 2 914 ms |
| **Arranque caliente** (mediana 3 rep.) | 306 ms | 2 700 ms |
| **Dependencias extras** | ninguna | starlette, uvicorn, pydantic, httpx, opentelemetry-api, pyjwt, … (29 paquetes) |

El SDK diseña para HTTP/SSE y bundlea uvicorn aunque se use solo stdio.
El protocolo que necesitamos es pequeño: se implementa en < 250 líneas sin
dependencias extra.

### 2. Estrategia de bundle: onedir compartido (Windows)

**Elegida: onedir compartido.** `build.spec` siempre produce `dist/ToMarkdown/`
con los dos `.exe` compartiendo `_internal/`. El instalador Inno Setup y el
portable usan esa misma carpeta; no hay código muerto ni modos alternativos.

#### Medidas reales (Windows, onedir integrado, #32 + #33)

| Métrica | Valor |
|---|---|
| Arranque frío (`initialize` + `tools/list`, sin conversión) | **~390 ms** |
| Primera conversión (carga del modelo incluida) | **~970 ms** |
| Segunda conversión del mismo archivo (caché) | **< 50 ms** |
| Rechazo fuera de carpeta permitida | inmediato, `isError: true` |
| RAM pico (proceso, una conversión pptx) | **~130 MB** |
| Tamaño carpeta instalada (`dist/ToMarkdown/`) | **~176 MB** |

#### Comparativa onefile vs onedir

| | Dos onefile | Onedir compartido |
|---|---|---|
| **Zip portable** | ~148 MB | ~77 MB |
| **Ahorro** | — | **~71 MB (~48%)** |

En onefile cada ejecutable bundlea Python + onnxruntime + magika de forma
independiente. En onedir ese payload se guarda una sola vez en `_internal/`.

---

## Archivos del servidor MCP

| Archivo | Rol |
|---|---|
| `app/mcp_server.py` | Servidor JSON-RPC 2.0: handle_message, run_stdio, herramientas, seguridad |
| `app/mcp_main.py` | Punto de entrada: argparse (--allow-dir, --version, --help), run_stdio |
| `tests/test_mcp_server.py` | Suite de tests: protocolo, seguridad de rutas, paginación, caché |
| `tests/test_mcp_smoke.py` | Tests de mcp_smoke.py: timeout, basura, respuestas faltantes |
| `build.spec` | Segundo EXE de consola con magika + onnxruntime + CONVERTER_IMPORTS; onedir |
| `scripts/mcp_smoke.py` | Smoke test del exe empaquetado: initialize, tools/list, conversión real, rechazo |
| `packaging/windows/installer.iss` | Instalador Inno Setup: carpeta onedir, limpieza de `_internal` y cierre del servidor abierto |

---

## Problemas Windows específicos (resueltos)

### stdout no es UTF-8 por defecto

```python
# En run_stdio(), antes de cualquier lectura o escritura:
sys.stdin.reconfigure(encoding="utf-8", errors="replace")
proto_fd = os.dup(1)
os.dup2(2, 1)
_proto_out = os.fdopen(proto_fd, "w", encoding="utf-8", newline="\n")
sys.stdout = sys.stderr
```

- MCP sobre stdio es NDJSON: cada mensaje JSON en una línea, encoding UTF-8.
- `newline="\n"` hace que `write()` emita `\n` y no `\r\n`. Sin esto, el `\r`
  extra corrompería el framing NDJSON del lado del cliente.
- `sys.stdout = sys.stderr` evita que prints de librerías ensucien el protocolo.

### Ruido en stdout de las librerías

Verificado que ninguna de las importaciones produce salida en stdout: `app.config`,
`markitdown`, `magika` y `onnxruntime` no imprimen nada al importarse. El logging
de la app va a stderr. En el `.exe` de Windows (windowed) `sys.stderr is None`,
pero el MCP server es `console=True`, así que stderr está disponible.

---

## Resultado del spike #31 (cliente real)

Probado con `claude mcp add tomarkdown-mcp-test <exe> --scope local`:

```
$ claude -p "Llama a list_supported_formats del servidor tomarkdown-mcp-test"
La herramienta respondió bien. Estos son los primeros 5 de los 17 formatos:
| .csv | CSV |
| .docx | Word |
| .epub | EPUB |
| .htm | HTML |
| .html | HTML |
```

`claude mcp list` informó `✔ Connected`. El servidor fue eliminado después de la prueba.

---

## Instalador y CI (#33)

El instalador Inno Setup (`packaging/windows/installer.iss`) instala la carpeta
`dist/ToMarkdown/` completa. El portable es un zip de esa misma carpeta (con
`ToMarkdown/` como raíz).

`build.yml` verifica el bundle en dos pasos:
1. `--self-check` sobre `dist/ToMarkdown/ToMarkdown.exe` (prueba la app)
2. `mcp_smoke.py` sobre `dist/ToMarkdown/tomarkdown-mcp.exe` (prueba el servidor)

Además prueba el instalador en el runner: upgrade desde v0.4.0, reinstalación
con el servidor abierto, smoke + --self-check sobre la instalación real, y
desinstalación.
