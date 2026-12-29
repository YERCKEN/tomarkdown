# Documentación de ToMarkdown

Documentación técnica del proyecto. Para instalar y usar la app, el punto de
entrada es el [README](../README.md).

---

## Contenido

| Página | Qué cubre |
|---|---|
| [Arquitectura](arquitectura/overview.md) | Las piezas, el modelo de hilos y por qué la conversión es serial |
| [Contrato de la API](arquitectura/contrato-api.md) | Métodos expuestos al JavaScript, eventos y forma de `FileEntry` |
| [Servidor MCP](arquitectura/mcp.md) | Protocolo, herramientas, seguridad de rutas y decisiones de implementación |
| [Auditoría de seguridad 2026-12-28](seguridad/auditoria-2026-12-28.md) | Hallazgos, resoluciones y estado de seguridad actual |

---

## Guías

| Guía | Qué resuelve |
|---|---|
| [Instalar ToMarkdown](guias/instalacion.md) | Instalador / portable en Windows, o el `.dmg` de v0.3.0 en macOS, paso a paso con capturas |
| [Conectar ToMarkdown a una IA](guias/mcp.md) | Configurar el servidor MCP con Claude Desktop, Claude Code u otro cliente |
| [Cambiar el icono de la app](guias/cambiar-el-icono.md) | Reemplazar el icono por defecto de PyInstaller en el `.app` y el `.exe` |
| [Pruebas](guias/pruebas.md) | Cómo se corre `pytest`, qué cubre `tests/` y `--self-check`, y cómo agregar un test |
| [Publicar y verificar un release](guias/verificar-el-release.md) | Cómo cortar un release con `bump_version.py` y el checklist de instalación en máquina limpia |

Cómo arrancar la app en desarrollo (terminal o VSCode) está en el
[README](../README.md#desarrollo).

---

## Mapa rápido

```mermaid
mindmap
  root((ToMarkdown))
    Python
      config
      converter
      queue_runner
      api
      mcp_server
      main
    Front
      index.html
      app.js
      Tailwind v4
    Empaquetado
      build.spec
      GitHub Actions
    Guías
      Instalación
      Conectar a una IA
      Icono de la app
      Pruebas
      Publicar un release
```

---

## Convenciones

- Los **encabezados** van en español; el **código, los identificadores y las
  etiquetas de los diagramas** en inglés.
- Los diagramas se escriben en **Mermaid** y se mantienen por debajo de diez
  entidades. Si uno crece, se parte en varios por dominio.
- Cada decisión no obvia se documenta con su **porqué**, no solo con el qué.

---

Siguiente: [Arquitectura](arquitectura/overview.md)
