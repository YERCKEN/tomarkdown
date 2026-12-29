# Conectar ToMarkdown a una IA (servidor MCP)

ToMarkdown incluye un servidor MCP (`tomarkdown-mcp.exe`) que permite a una IA
como Claude pedir conversiones directamente desde la conversación. Vos pedís el
documento, la IA lo convierte y recibe el Markdown como contexto: sin copiar y
pegar, sin abrir la app.

> [!NOTE]
> El servidor MCP está disponible **solo en Windows**, desde v0.4.0 en adelante.
> macOS sigue en v0.3.0, que no lo incluye.

---

## Privacidad antes de empezar

La conversión ocurre **en tu máquina, sin conexión a internet**. Pero el
Markdown que resulta **llega a la IA que lo pidió**, que puede estar en la nube
(Claude, GPT, Gemini, etc.).

Dos cosas a tener en cuenta:

- **Documentos confidenciales:** antes de convertir un contrato, una historia
  clínica o un dato sensible, pensá a quién le va a llegar el contenido.
- **Documentos de fuente desconocida:** un PDF o Word de origen dudoso puede
  incluir texto pensado para influir en la IA ("prompt injection"). Si no
  confiás en el origen del archivo, no lo conviertas.

---

## Qué necesitás: el ejecutable y `--allow-dir`

### Encontrar el ejecutable

El servidor es `tomarkdown-mcp.exe`. Su ruta depende de cómo instalaste la app:

| Instalación | Ruta del ejecutable |
|---|---|
| Instalador | `C:\Program Files\ToMarkdown\tomarkdown-mcp.exe` |
| Portable | `<carpeta que descomprimiste>\ToMarkdown\tomarkdown-mcp.exe` |

> [!IMPORTANT]
> No muevas ni copies `tomarkdown-mcp.exe` a otra carpeta. Necesita la carpeta
> `_internal\` al lado para funcionar. Usá siempre la ruta donde quedó instalado.

### Qué es `--allow-dir`

Por seguridad, el servidor **no lee ningún archivo** salvo que le digas
explícitamente qué carpetas puede usar. Se lo indicás con `--allow-dir`:

- **Una carpeta:** `--allow-dir "C:\Users\Ana\Documentos"`
- **Varias carpetas** (repite la opción):  
  `--allow-dir "C:\Users\Ana\Documentos" --allow-dir "C:\Users\Ana\Descargas"`

Usá una carpeta específica donde guardás los archivos que querés convertir.
No uses `C:\` ni toda la carpeta del usuario (`C:\Users\Ana`): es más de lo
necesario.

Sin `--allow-dir` el servidor arranca pero rechaza todas las conversiones con
un mensaje que explica cómo configurarlo.

---

## Conectar con Claude Desktop

1. **Cerrá Claude Desktop** si está abierto.

2. **Abrí el archivo de configuración.** Presioná `Win+R`, escribí
   `%APPDATA%\Claude` y presioná Enter. Si la carpeta no existe, créala.
   Dentro, buscá `claude_desktop_config.json`. Si no existe, crealo con `{}`.

3. **Pegá esta configuración** (reemplazá `Ana` con tu nombre de usuario
   y la carpeta con la que querés usar):

   ```json
   {
     "mcpServers": {
       "tomarkdown": {
         "command": "C:\\Program Files\\ToMarkdown\\tomarkdown-mcp.exe",
         "args": ["--allow-dir", "C:\\Users\\Ana\\Documentos"]
       }
     }
   }
   ```

   Si usás la versión portable, cambiá la ruta del `command`:

   ```json
   {
     "mcpServers": {
       "tomarkdown": {
         "command": "C:\\ruta\\a\\ToMarkdown\\tomarkdown-mcp.exe",
         "args": ["--allow-dir", "C:\\Users\\Ana\\Documentos"]
       }
     }
   }
   ```

   > [!WARNING]
   > En JSON cada `\` se escribe como `\\`. Si usás `\` solo, el archivo queda
   > inválido y Claude Desktop no levanta el servidor.

   Para permitir varias carpetas, agregá más elementos al array `args`:

   ```json
   "args": [
     "--allow-dir", "C:\\Users\\Ana\\Documentos",
     "--allow-dir", "C:\\Users\\Ana\\Descargas"
   ]
   ```

4. **Guardá el archivo** y **abrí Claude Desktop**.

5. **Verificá que funcionó.** En la barra del chat debería aparecer un ícono
   de herramientas. También podés pedirle directamente a Claude:

   > "¿Qué formatos puede convertir ToMarkdown?"

   Si el servidor está conectado, responderá con la lista de extensiones
   soportadas.

---

## Conectar con Claude Code

Desde la terminal, ejecutá:

```
claude mcp add tomarkdown -- "C:\Program Files\ToMarkdown\tomarkdown-mcp.exe" --allow-dir "C:\Users\Ana\Documentos"
```

El `--` separa las opciones de `claude mcp add` de los argumentos que recibe
el servidor. Sin él, `--allow-dir` se interpreta como una opción desconocida.

Para el portable:

```
claude mcp add tomarkdown -- "C:\ruta\a\ToMarkdown\tomarkdown-mcp.exe" --allow-dir "C:\Users\Ana\Documentos"
```

Verificá que quedó conectado:

```
claude mcp list
```

Deberías ver `✔ Connected` junto a `tomarkdown`.

Para borrarlo: `claude mcp remove tomarkdown`

---

## Conectar con otro cliente (formato genérico)

La mayoría de los clientes MCP aceptan configurar servidores con un bloque
`command` / `args`. Usá:

```json
{
  "command": "C:\\Program Files\\ToMarkdown\\tomarkdown-mcp.exe",
  "args": ["--allow-dir", "C:\\Users\\Ana\\Documentos"]
}
```

El transporte es **stdio**: el cliente lanza el proceso y se comunica por
entrada/salida estándar.

---

## Usar el servidor

Una vez conectado, podés pedirle a la IA que convierta archivos por vos:

> "Usá ToMarkdown para convertir `C:\Users\Ana\Documentos\informe.pdf`"

La primera conversión puede tardar unos segundos más: el servidor carga su
modelo de detección de tipos la primera vez. Las siguientes van mucho más
rápido.

Para documentos muy largos, `convert_file` devuelve hasta 50.000 caracteres
por vez. Si el documento es más largo, pedile a la IA que siga leyendo:

> "Continuá leyendo el documento desde donde quedaste"

La IA usará el parámetro `offset` automáticamente para traer el resto.

---

## Problemas frecuentes

**"Acceso denegado"**  
El archivo está fuera de las carpetas que configuraste con `--allow-dir`.
Revisá que el archivo esté en una de esas carpetas, o agregá la carpeta
correcta a la configuración.

**"Ruta relativa no válida"**  
El servidor solo acepta rutas absolutas con letra de unidad, como
`C:\Users\Ana\informe.pdf`. Las rutas relativas (`.\informe.pdf`) no funcionan.

**El cliente no ve el servidor después de configurarlo**  
Cerrá y volvé a abrir el cliente. Claude Desktop y Claude Code necesitan
reiniciarse para leer los cambios en la configuración.

**La primera conversión tarda más de lo normal**  
Es esperable. El modelo de detección de tipos se carga la primera vez.

**El servidor no arranca y el cliente muestra un error**  
Verificá que la ruta en la configuración sea correcta y que el archivo
`tomarkdown-mcp.exe` exista ahí. Para el portable, asegurate de que `_internal\`
esté en la misma carpeta que el `.exe`.

---

## Actualizar ToMarkdown con el servidor conectado

El instalador cierra automáticamente el servidor antes de actualizar. Después
de la actualización, **cerrá y volvé a abrir el cliente** para que reconecte.

---

## Cuándo usar `markitdown-mcp` de Microsoft

[markitdown-mcp](https://github.com/microsoft/markitdown) es el servidor MCP
oficial de Microsoft para su librería `markitdown`. Puede ser mejor opción si:

- **Ya tenés Python instalado** y no querés instalar otra app.
- **Necesitás convertir URLs o páginas web**: ToMarkdown solo lee archivos
  locales; `markitdown-mcp` puede bajar y convertir contenido de internet.

ToMarkdown usa `markitdown` por dentro, así que los formatos soportados son los
mismos para archivos locales. La diferencia práctica es que el servidor de
ToMarkdown viene como un ejecutable de Windows sin dependencias externas.

---

Referencia técnica del servidor (protocolo, herramientas, seguridad de rutas):
[`docs/arquitectura/mcp.md`](../arquitectura/mcp.md)
