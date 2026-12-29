# Publicar y verificar un release

Cómo cortar un release y cómo comprobar, en una máquina sin entorno de
desarrollo, que el artefacto publicado se instala y funciona como dice el
[README](../../README.md).

---

## El modelo de ramas

- **`develop`**: integración. Todo lo nuevo entra acá (por PR).
- **`main`**: producción. Lo que está en `main` **es** el último release.

El release se dispara al mergear `develop` en `main`. No se taggea a mano: el
workflow lee `__version__` de `app/config.py` y, si todavía no existe el tag
`vX.Y.Z`, lo crea y publica. Mergear a `main` sin subir la versión no publica
nada.

---

## 1. Cortar el release

En `develop`, con la suíte en verde:

```bash
uv run pytest
uv run python scripts/bump_version.py minor     # major | minor | patch
```

`bump_version.py` sube `__version__` en `app/config.py` y hace el commit
`chore: release vX.Y.Z`. **No taggea ni pushea.**

Después, en el mismo commit:

1. Mover los cambios de `[Unreleased]` a una sección `[X.Y.Z]` con la fecha en
   [`CHANGELOG.md`](../../CHANGELOG.md), y actualizar los links del pie
   (`[Unreleased]` y `[X.Y.Z]`). `git commit --amend --no-edit`.
2. (Recomendado) dry-run de los binarios antes del PR:

   ```bash
   gh workflow run build.yml --ref develop     # o la rama release/*
   ```

   Empaqueta Windows y corre `--self-check`, sin publicar. Bajar los
   artefactos y probar la instalación en una máquina limpia (sección 2).
3. Abrir un **PR de `develop` a `main`** y mergearlo.

El merge a `main` dispara [`build.yml`](../../.github/workflows/build.yml):

```mermaid
graph LR;
    MERGE["merge a main"] --> CHK["check<br/>__version__ sin tag?"];
    CHK --> TEST["pytest"];
    TEST --> PACK["pyinstaller"];
    PACK --> SELF["--self-check<br/>(carpeta de muestras)"];
    SELF --> ART["Setup.exe · zip portable<br/>+ SHA256SUMS"];
    ART --> ATT["attestation<br/>de procedencia"];
    ATT --> REL["tag vX.Y.Z + release en GitHub"];
```

> [!NOTE]
> Las notas del release salen de la sección `[X.Y.Z]` del `CHANGELOG.md` (por eso
> el paso de moverla desde `[Unreleased]` **antes** del merge), más un link
> «Changelog completo» al `compare` con el tag anterior. No se usa el
> autogenerador de GitHub.

---

## 2. Verificar en una máquina limpia

`--self-check` prueba que el bundle está completo, pero no que se instale ni que
Gatekeeper / SmartScreen se comporten como documenta el README. Eso se prueba a
mano, una vez por release, en una máquina (o VM) **sin** Python ni el repo.

Copiá el bloque de la plataforma a un comentario del issue del release y marcá
cada casilla.

### macOS (en pausa)

> [!NOTE]
> Desde v0.4.0 no se publica ni se prueba macOS: queda en v0.3.0. Este checklist
> se conserva para cuando se retome.

Ideal: un Mac (o VM) con **macOS 11**, que es el mínimo declarado
(`LSMinimumSystemVersion`).

- [ ] Bajar `ToMarkdown-x.y.z.dmg` desde la página de releases **con el
      navegador** (así queda con la marca de cuarentena real).
- [ ] Montar el `.dmg`: se ve `ToMarkdown.app` y el alias a `Aplicaciones`.
- [ ] Arrastrar `ToMarkdown.app` a `Aplicaciones`.
- [ ] Doble clic: aparece *«no se puede abrir porque proviene de un desarrollador
      no identificado»*.
- [ ] Clic derecho → **Abrir** → **Abrir**: la ventana abre.
- [ ] Arrastrar un `.pdf` y un `.docx` reales a la ventana y convertirlos: quedan
      en `done`.
- [ ] «Guardar todo»: el diálogo de carpeta abre y los `.md` se escriben.
- [ ] «Mostrar en el explorador» de un archivo guardado abre el Finder en su
      carpeta.
- [ ] Cerrar y reabrir con doble clic normal: ya no pide confirmación.
- [ ] En terminal:
      `/Applications/ToMarkdown.app/Contents/MacOS/ToMarkdown --self-check`
      sale con código 0.

### Windows

Ideal: Windows 11 recién instalado.

- [ ] Bajar `ToMarkdown-Setup-x.y.z.exe` con el navegador.
- [ ] Ejecutarlo: SmartScreen avisa → **Más información** → **Ejecutar de todas
      formas**.
- [ ] El instalador corre, pide elevación (UAC) e instala en Archivos de
      programa.
- [ ] Abrir **ToMarkdown** desde el menú inicio: la ventana abre.
- [ ] Convertir un `.pdf` y un `.xlsx` reales arrastrándolos a la ventana.
- [ ] «Guardar todo» y «Mostrar en el explorador» funcionan con los diálogos
      nativos.
- [ ] Desinstalar desde *Aplicaciones instaladas*: se va limpio, sin dejar la
      carpeta ni accesos.
- [ ] Aparte, probar el portable `ToMarkdown-x.y.z-portable.zip`: descomprimir y
      ejecutar `ToMarkdown\ToMarkdown.exe` sin instalar.
- [ ] Conectar `tomarkdown-mcp.exe` a un cliente con la
      [guía del servidor MCP](mcp.md) y convertir un archivo.

---

## 3. Verificar procedencia e integridad

Cada release publica un archivo `SHA256SUMS` y una attestation de procedencia
enlazada al workflow que produjo los binarios. No hace falta instalar nada extra
para verificar el hash; para la attestation se necesita `gh` CLI.

### 3.1 Verificar el hash SHA256 (PowerShell, sin instalar nada)

```powershell
# Sustituye X.Y.Z por la versión descargada
(Get-FileHash ToMarkdown-Setup-X.Y.Z.exe -Algorithm SHA256).Hash
```

Compara la salida (en mayúsculas) con la línea correspondiente de `SHA256SUMS`:

```
<HASH>  ToMarkdown-Setup-X.Y.Z.exe
```

Ambas deben coincidir exactamente. Repite para `ToMarkdown-X.Y.Z-portable.zip`
si descargaste el portable.

### 3.2 Verificar la attestation de procedencia (gh CLI)

La attestation prueba que el archivo fue producido por el workflow oficial del
repositorio (no solo que coincide un hash).

```bash
gh attestation verify ToMarkdown-Setup-X.Y.Z.exe --repo YERCKEN/tomarkdown
```

Una salida exitosa tiene la forma:

```
Loaded digest sha256:<HASH> for file://ToMarkdown-Setup-X.Y.Z.exe
Loaded 1 attestation from GitHub API
✓ Verification succeeded!
```

Si el archivo fue alterado o no proviene del workflow oficial, el comando termina
con error.

---

## 4. Anotar el resultado

Pegar el checklist completado como comentario en el issue del release (o en
[#4](https://github.com/YERCKEN/tomarkdown/issues/4) para la primera vuelta). Si
algún paso no salió como dice el README, corregir el README en el mismo PR que
arregle el problema.

Incluir también el resultado de la verificación de hash y attestation de la
sección 3: si alguna falla, no publicar el release hasta investigar la causa.

---

Anterior: [Pruebas](pruebas.md) · Siguiente: [Índice](../index.md)
