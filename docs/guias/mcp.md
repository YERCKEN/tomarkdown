# Conectar ToMarkdown a una IA (servidor MCP)

ToMarkdown incluye un servidor MCP, `tomarkdown-mcp.exe`. Con él, una IA como
Claude puede leer tus PDF, Word o Excel desde la conversación: le pides el
documento y ella lo convierte, sin que abras la app ni copies y pegues.

> [!NOTE]
> Disponible **solo en Windows, desde v0.5.0**. En macOS la última versión
> publicada es v0.3.0, que no lo incluye.

---

## Antes de empezar: qué sale de tu PC

La conversión se hace **en tu máquina y sin internet**. Pero el texto convertido
**llega a la IA que lo pidió**, que puede estar en la nube.

- **Documentos confidenciales:** permite solo carpetas cuyo contenido te parezca
  bien compartir con esa IA.
- **Documentos de origen dudoso:** pueden traer texto escrito para manipular a la
  IA. El servidor marca el contenido como «del documento», pero eso no lo impide.

---

## La forma rápida: que lo haga un agente

1. En ToMarkdown, abre **Conectar a una IA** y elige la carpeta que podrá leer.
2. Pulsa **Copiar instrucciones** y pégalas en un agente que pueda usar la
   terminal de tu equipo, como Claude Code.
3. Abre una sesión nueva y [pruébalo](#3-pruébalo).

Si no eliges carpeta, el agente te la pregunta. Para pasárselas a alguien, usa
**Copiar para otra persona**: no llevan las rutas de tu equipo, y su agente busca
ToMarkdown en el suyo. Si después mueves la carpeta del portable, repite estos
pasos. Para hacerlo a mano, sigue leyendo.

---

## 1. Ubica el ejecutable y elige una carpeta

| Instalación | Ruta del servidor |
|---|---|
| Instalador | `C:\Program Files\ToMarkdown\tomarkdown-mcp.exe` |
| Portable | `ToMarkdown\tomarkdown-mcp.exe`, dentro de donde descomprimiste el zip |

No muevas el `.exe` solo: necesita la carpeta `_internal` a su lado.

El servidor **solo lee las carpetas que le indiques** con `--allow-dir`, y también
lo que haya dentro de ellas. Elige una concreta, por ejemplo
`C:\Users\Ana\Documents\Para la IA`, y no `C:\` ni toda tu carpeta de usuario.
Tiene que existir antes de conectar.

> [!TIP]
> Copia la ruta real: en el Explorador, clic derecho sobre la carpeta →
> **Copiar como ruta de acceso**. Lo que Windows muestra como «Documentos» suele
> llamarse `Documents` en disco, o estar dentro de `OneDrive`.

---

## 2. Conecta tu cliente

### Claude Desktop

1. Abre **Configuración → Desarrollador → Editar configuración**. Se abre la
   carpeta donde está `claude_desktop_config.json`.
2. Abre ese archivo con el Bloc de notas y agrega el servidor, con tu carpeta:

   ```json
   {
     "mcpServers": {
       "tomarkdown": {
         "command": "C:\\Program Files\\ToMarkdown\\tomarkdown-mcp.exe",
         "args": ["--allow-dir", "C:\\Users\\Ana\\Documents\\Para la IA"]
       }
     }
   }
   ```

   Cada `\` se escribe doble (`\\`). Si el archivo ya tenía contenido, no lo
   borres: agrega solo el bloque `"tomarkdown"` dentro de `"mcpServers"`.
3. Guarda y **cierra Claude Desktop del todo**, también desde el icono junto al
   reloj. Vuelve a abrirlo.

### Claude Code

```
claude mcp add --scope user tomarkdown -- "C:\Program Files\ToMarkdown\tomarkdown-mcp.exe" --allow-dir "C:\Users\Ana\Documents\Para la IA"
```

`--scope user` lo deja disponible en todos tus proyectos. Compruébalo con
`claude mcp list`: debe aparecer `tomarkdown` como conectado. Para quitarlo,
`claude mcp remove --scope user tomarkdown`.

### Otro cliente

Cualquier cliente que admita servidores MCP locales por **stdio** pide lo mismo:
un `command` (la ruta del `.exe`) y unos `args`:

```json
{
  "command": "C:\\Program Files\\ToMarkdown\\tomarkdown-mcp.exe",
  "args": ["--allow-dir", "C:\\Users\\Ana\\Documents\\Para la IA"]
}
```

### Varias carpetas

Repite la opción por cada una:

```json
"args": ["--allow-dir", "C:\\Contratos", "--allow-dir", "C:\\Informes"]
```

---

## 3. Pruébalo

Pídele a la IA:

> ¿Qué formatos puede convertir ToMarkdown?

Debe responder con la lista de formatos. Después, con un archivo tuyo:

> Usa ToMarkdown para leer `C:\Users\Ana\Documents\Para la IA\informe.pdf` y
> resúmelo.

Los documentos largos se entregan por partes de 50.000 caracteres. Si la IA se
queda a medias, pídele que siga leyendo.

---

## Problemas frecuentes

| Qué ves | Qué hacer |
|---|---|
| «Acceso denegado» | El archivo no está en una carpeta permitida, no existe, o la ruta no es completa. Tiene que empezar por la letra de unidad (`C:\...`); las rutas de red (`\\servidor\...`) no se admiten |
| «No hay carpetas permitidas configuradas» | Falta `--allow-dir` en la configuración |
| El servidor no conecta | Revisa que existan el `.exe` y todas las carpetas de `--allow-dir`: si falta una, el servidor no arranca. En JSON, revisa que cada `\` esté doble |
| La IA no ve el servidor | Cierra el cliente del todo y vuelve a abrirlo |
| La primera conversión tarda un poco más | Es normal: carga el conversor la primera vez |

---

## Actualizar o desinstalar

El instalador detiene el servidor si está en uso. Después de actualizar, cierra y
abre el cliente para que se conecte de nuevo. Con el portable, cierra el cliente
antes de reemplazar la carpeta.

---

## ¿Y `markitdown-mcp` de Microsoft?

Microsoft publica
[`markitdown-mcp`](https://github.com/microsoft/markitdown/tree/main/packages/markitdown-mcp),
basado en la misma librería que usa ToMarkdown. Te conviene si ya trabajas con
Python o si necesitas convertir direcciones web. El de ToMarkdown no necesita
Python, no se conecta a internet y se limita a las carpetas que elijas.

---

Detalles técnicos: [Servidor MCP](../arquitectura/mcp.md)
