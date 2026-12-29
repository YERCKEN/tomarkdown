# Changelog

Todos los cambios relevantes de ToMarkdown se anotan acá.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el
versionado sigue [SemVer](https://semver.org/lang/es/). Cada cambio que se
mergea a `develop` suma una línea en `[Unreleased]`; al publicar un release esas
líneas pasan a una sección con número y fecha.

## [Unreleased]

## [0.6.1] - 2026-12-28

Conectar a una IA, con menos formas de equivocarse. Probada en Windows 11.

### Added

- «Conectar a una IA»: botón **Copiar para otra persona**, con instrucciones que
  no llevan las rutas de tu equipo.

### Changed

- Si el agente no encuentra ToMarkdown, lo busca donde se instaló y, si no,
  pregunta dónde está antes de pedir que lo instales. Sirve para el portable.
- El comando y la configuración para hacerlo a mano se pueden copiar solo después
  de elegir la carpeta: antes llevaban una de ejemplo.

## [0.6.0] - 2026-12-28

Conectar ToMarkdown a una IA, ahora desde la propia app. Probada en Windows 11.

### Added

- Pantalla **«Conectar a una IA»**: eliges la carpeta y copias unas instrucciones
  para que un agente, como Claude Code, conecte el servidor MCP por ti. También
  trae el comando y la configuración para hacerlo a mano.

## [0.5.0] - 2026-12-28

ToMarkdown se conecta a Claude y a otras IA. Probada en Windows 11.

### Added

- **Servidor MCP** (`tomarkdown-mcp.exe`), incluido en el instalador y en el
  portable: una IA puede convertir tus documentos sin que abras la app. Funciona
  sin internet, sin Python y solo lee las carpetas que le indiques (#31, #32, #33).
- [Guía para conectarlo](https://github.com/YERCKEN/tomarkdown/blob/main/docs/guias/mcp.md)
  a Claude Desktop, Claude Code y otros clientes (#34).

### Changed

- **El portable ahora es una carpeta**, no un solo `.exe`: `ToMarkdown.exe`
  necesita `_internal` a su lado (#33).
- CI instala la app, la actualiza desde v0.4.0 y con el servidor en uso, y la
  desinstala antes de publicar (#33).

### Fixed

- La app ya no se cae si otro programa la abre con una codificación antigua de
  Windows en la salida de errores.
- El `--self-check` de CI espera a que la app termine antes de dar el resultado
  por bueno.

## [0.4.0] - 2026-12-28

Seguridad y robustez, a partir de la auditoría de
[kendrick25](https://github.com/kendrick25). Qué se hizo con cada hallazgo:
[resolución de la auditoría](https://github.com/YERCKEN/tomarkdown/blob/main/docs/seguridad/auditoria-2026-12-28.md). Probada en
Windows 11.

### Added

- `SHA256SUMS` y attestation de procedencia en cada release, para comprobar que
  un binario descargado salió del workflow (#23).
- `SECURITY.md`, con el canal para reportar vulnerabilidades (#23).
- Auditoría de las dependencias de Python en CI, en cada cambio y semanal (#22).
- Dependabot para GitHub Actions, npm y uv (#19).

### Changed

- **Foco en Windows.** Las pruebas y los paquetes nuevos son solo para Windows;
  la versión de macOS queda en
  [v0.3.0](https://github.com/YERCKEN/tomarkdown/releases/tag/v0.3.0). El código
  sigue siendo multiplataforma.
- Un `.zip` tiene límites: 1.000 archivos, 500 MB descomprimidos y 3 niveles de
  zips anidados. Si los supera, se rechaza con un mensaje que dice cuál (#24).

### Fixed

- Un archivo cifrado o dañado dentro de un `.zip` ya no hace fallar el zip
  entero: se convierte el resto y ese archivo queda marcado con error (#25).
- El `.md` de un `.zip` ya no incluye la ruta local del archivo, que podía
  revelar el nombre de usuario (#26).
- Al reintentar un `.zip` que había fallado, sus archivos internos ya no se
  quedan en error (#27).
- Volver a convertir justo al terminar la cola, o limpiarla durante una
  conversión, ya no deja la app en un estado incorrecto (#27).
- Guardar ya no falla en silencio si el texto trae caracteres inválidos: se
  reemplazan por `?` (#29).
- `scripts/bump_version.py` ya no se corta en la consola de Windows.
- El mensaje de error largo de una fila ya no aparece cortado por el principio.

### Security

- Dependencias que van en el binario actualizadas (markitdown 0.1.10, Pillow
  13.0.0, urllib3, certifi, soupsieve): de 53 avisos conocidos a uno, sin parche
  publicado y en una función que la app no usa directamente (#22).
- Content-Security-Policy en la ventana: bloquea JavaScript en línea y orígenes
  remotos (#28).
- Workflows con permisos mínimos, acciones fijadas a un commit y dependencias
  bloqueadas (#18, #19, #23).
- `source-map-js` 1.2.2, solo para desarrollo (#20), y `.env` en `.gitignore` (#21).

## [0.3.0] - 2026-09-09

Primera versión de producción. Verificada en macOS (Apple Silicon) y Windows 11.

### Added

- Soltar (o elegir) una **carpeta** ahora avisa en vez de ignorarla en silencio;
  el aviso distingue carpetas de formatos no soportados.
- El diálogo de **guardar** arranca en la última carpeta usada y la recuerda
  (`settings.json`, un solo valor, en el dir de config del SO). Nuevo módulo
  `app/settings.py`.
- `ruff` (lint + formato) configurado y corriendo en CI (`ci.yml`).
- Pegar archivos con **`Cmd+V`/`Ctrl+V`**, además de arrastrar o «Examinar».
  Nuevo módulo `app/clipboard.py` (lee el portapapeles nativo del SO, ya que
  pywebview no expone esto), con `pyobjc`/`pywin32` como dependencias
  condicionadas por plataforma. Un hint junto al cursor avisa cuando hay algo
  pegable.
- Cada fila de la cola muestra un **chip de color** según su estado, y las
  filas terminadas suman un lavado verde tenue.
- Una vez guardado, el botón de **volver a guardar** queda disponible junto a
  «Mostrar en el explorador», en vez de reemplazarlo.
- Con algo copiado en el portapapeles, la zona de arrastre muestra un
  **spotlight** rojo sutil que sigue al cursor; el hint y el spotlight solo
  aparecen mientras el cursor está sobre la zona.
- **Tooltip** para todos los botones icon-only (ayuda, limpiar cola, cerrar,
  guardar/revelar de cada fila), con el mismo texto que ya tenían como
  `aria-label`.
- La ayuda («¿Qué hace ToMarkdown?») aclara que un `.zip` termina en un
  **único** `.md`, no en uno por archivo interno.
- La fila de un `.zip` puede desplegar el **árbol de su contenido** (carpetas y
  archivos), con el estado de cada archivo interno: `en espera`/`no soportado`
  antes de convertir (según su extensión), y `listo`/`error` una vez que el
  zip entero termina (markitdown no expone progreso por archivo interno, así
  que es un salto de estado, no una barra en vivo).
- Carpeta `samples/` con documentos de ejemplo reales (un PDF con tablas, un
  Excel de miles de filas, un `.zip` con carpetas y un archivo no soportado)
  para pruebas manuales. Fuentes y licencias en `samples/README.md`.
- Guía de instalación paso a paso con capturas
  ([`docs/guias/instalacion.md`](docs/guias/instalacion.md)) y capturas de la
  app en el README (#14).

### Changed

- El aviso de archivos rechazados suma margen respecto del footer y un tinte
  rojo sutil (antes quedaba pegado, sin ningún acento visual).
- Las notas de cada release salen de la sección del `CHANGELOG` (más un link al
  `compare`), no del autogenerador de GitHub.
- El release se publica al mergear a `main` (antes: al pushear un tag `v*`).
  `main` es la rama de producción (= último release), `develop` la de
  integración. El workflow crea el tag `vX.Y.Z` desde `__version__`.

### Fixed

- Windows: «Mostrar en el explorador» abría «Documentos» en vez de seleccionar
  el `.md` guardado cuando la ruta tenía un espacio. `explorer /select,` va
  como string, no como lista de argumentos.

### Tests

- `test_api.py` cubre `on_native_drop`, el ciclo de estado de `start_conversion`
  y `save_all` (fixture `fake_window`). Nuevo `test_settings.py`.
- Nuevo `test_clipboard.py`: dispatch por plataforma y manejo de errores del
  portapapeles nativo.

### Known limitations

- El binario de macOS es solo para Apple Silicon.
- Ni el `.app` ni el `.exe` están firmados con una cuenta de desarrollador, así
  que la primera vez el SO avisa (ver la
  [guía de instalación](docs/guias/instalacion.md)).

## [0.2.0] - 2026-09-03

Pipeline de publicación endurecido. Verificado en Windows 11 y en dos Macs con
Apple Silicon (ver issue #4).

### Added

- Workflow `ci.yml`: `pytest` en cada push a `develop`/`main` y en cada pull
  request.
- `build.yml` valida, en un tag, que `vX.Y.Z` coincide con `__version__`.
- `--self-check` importa los módulos de los converters (`CONVERTER_IMPORTS`) y
  acepta carpetas; `scripts/gen_selfcheck_samples.py` arma una muestra mínima de
  cada formato pesado y CI corre `--self-check` del binario contra ella.
- `scripts/bump_version.py`: sube `__version__`, y deja el commit y el tag de
  release listos (sin push).
- Guía [Publicar y verificar un release](docs/guias/verificar-el-release.md) con
  el checklist de instalación en máquina limpia.

### Changed

- El release de macOS es un `.dmg` (con alias a `/Applications`) en vez de un zip
  con el `.app` suelto.
- El release de Windows suma un instalador de Inno Setup
  (`packaging/windows/installer.iss`) junto al zip portable del `.exe`.

## [0.1.0] - 2026-08-31

Primera versión publicada.

### Added

- Conversión de documentos a Markdown con
  [microsoft/markitdown](https://github.com/microsoft/markitdown), en una app de
  escritorio nativa de una sola ventana (pywebview), sin HTTP, sin backend y sin
  telemetría.
- Arrastrar y soltar archivos con rutas reales del disco, más un diálogo nativo
  de selección múltiple.
- Cola de conversión serial: un archivo a la vez, con barra general determinada
  y animación indeterminada en la fila activa. Un archivo con error no detiene
  la cola; la cancelación deja terminar el archivo en curso.
- Guardado de los `.md`: uno por uno («guardar como») o todos juntos en una
  carpeta, con sufijo numérico para no pisar archivos. «Mostrar en el
  explorador» del archivo guardado.
- Formatos soportados: `pdf`, `docx`, `pptx`, `xlsx`, `xls`, `msg`, `epub`,
  `html`, `htm`, `xml`, `json`, `csv`, `txt`, `md`, `markdown`, `ipynb`, `zip`.
- Interfaz dark, copy en español, mensajes de error que explican y no se
  disculpan. Pantalla «Qué hace ToMarkdown».
- `--self-check`: convierte una muestra sin abrir la ventana, para verificar un
  bundle empaquetado.
- Empaquetado con PyInstaller: `.app` para macOS (Apple Silicon) y `.exe` para
  Windows, publicados por GitHub Actions al taggear `v*`.
- Icono propio del binario y `THIRD-PARTY-LICENSES.md` generado al empaquetar.

### Known limitations

- El binario de macOS es solo para Apple Silicon.
- Ni el `.app` ni el `.exe` están firmados con una cuenta de desarrollador.

[Unreleased]: https://github.com/YERCKEN/tomarkdown/compare/v0.6.1...HEAD
[0.6.1]: https://github.com/YERCKEN/tomarkdown/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/YERCKEN/tomarkdown/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/YERCKEN/tomarkdown/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/YERCKEN/tomarkdown/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/YERCKEN/tomarkdown/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/YERCKEN/tomarkdown/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/YERCKEN/tomarkdown/releases/tag/v0.1.0
