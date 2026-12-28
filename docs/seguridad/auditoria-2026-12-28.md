# Auditoría de seguridad — 2026-12-28

Revisión externa del commit `e0d3660` realizada por
[kendrick25](https://github.com/kendrick25). Nota obtenida: 44/100.

Este documento registra qué se hizo con cada hallazgo y por qué, para que
alguien ajeno al proyecto pueda evaluar el estado de seguridad actual.

---

## Qué se auditó

ToMarkdown es una app de escritorio nativa (una sola ventana) que convierte
documentos a Markdown. No tiene backend propio ni telemetría. pywebview sirve los
archivos del front desde un servidor local en `127.0.0.1`, que no acepta
conexiones de otras máquinas. La superficie de ataque es principalmente:

- los archivos que el usuario arrastra o pega,
- el código JavaScript que se ejecuta en el WebView,
- los workflows de CI/CD de GitHub Actions,
- las dependencias de Python (van en el binario) y de npm (solo desarrollo).

El informe revisó el código, los workflows, el historial en busca de claves y los
paquetes de npm. **No revisó las dependencias de Python**; eso se hizo aparte (ver
abajo).

---

## Tabla de hallazgos

| Hallazgo | Resolución | Issue | Qué se cambió |
|---|---|---|---|
| Permisos de escritura globales en workflows | Corregido | [#18] | `build.yml` y `ci.yml` usan `permissions: contents: read` en la raíz; `contents: write` solo en el job `release` que crea el tag y sube los assets |
| Acciones sin fijar a un commit SHA | Corregido | [#19] | Todas las acciones de terceros y oficiales fijadas a SHA; Dependabot configurado para mantenerlos al día |
| `source-map-js` vulnerable (CVE en npm) | Corregido | [#20] | Actualizado de 1.2.1 a 1.2.2; solo dev, no va en el binario ni en el instalador |
| Falta `.env` en `.gitignore` | Corregido | [#21] | `.gitignore` amplía los patrones `.env` y `.env.*` |
| `new Function()` en `.venv/.../api.js` (crítico) | Descartado | — | Código de pywebview dentro del entorno virtual, no del repositorio; `.venv/` no se versiona |
| `innerHTML` sin sanitizar | Sin XSS encontrado | [#28] | Los datos pasan por `esc()` antes de llegar al DOM; una CSP bloquea además el JavaScript en línea y los orígenes remotos (necesita `'unsafe-eval'` porque pywebview lo usa en su puente); pruebas añadidas con nombres hostiles |
| Comparación no constante de `signature` | Falso positivo | — | Es la firma de caché de una fila de la interfaz (sus campos visibles), no un secreto ni un token de autenticación |
| Falta endpoint `/health` y `error.tsx` | No aplica | — | App de escritorio sin servidor propio ni Next.js |

[#18]: https://github.com/YERCKEN/tomarkdown/issues/18
[#19]: https://github.com/YERCKEN/tomarkdown/issues/19
[#20]: https://github.com/YERCKEN/tomarkdown/issues/20
[#21]: https://github.com/YERCKEN/tomarkdown/issues/21
[#28]: https://github.com/YERCKEN/tomarkdown/issues/28

---

## Dependencias de Python

Revisión propia, no incluida en el informe. Antes había 53 avisos en 5 paquetes. Tras actualizar las
dependencias (#22, que incluyó subir markitdown a 0.1.10) queda un solo aviso
activo:

- **CVE-2026-137940** — desbordamiento en `ImageMath` de Pillow 13.0.0
  (`INT32_MIN / -1`). ToMarkdown no llama a `ImageMath` directamente; markitdown
  usa Pillow solo para extracción de imágenes en documentos. Sin versión
  corregida publicada a la fecha. Suprimido en `audit.yml` con justificación
  explícita hasta que salga parche.

El workflow `audit.yml` corre en cada push/PR y semanalmente para detectar
avisos nuevos sin necesidad de un commit.

---

## Publicación de binarios

El workflow `build.yml` (#23) genera attestations OIDC (GitHub Artifact
Attestations) para cada binario publicado, lo que permite verificar la cadena de
custodia del ejecutable desde el código fuente hasta el release.

---

## Lo que la auditoría no cubría

La auditoría se basó en un snapshot del código. Los siguientes aspectos quedan
fuera de su alcance o no fueron evaluados:

- **Comportamiento en tiempo de ejecución**: la CSP fue verificada manualmente
  en la app real en Windows (bloquea `onerror` inyectado; arrastrar, pegar,
  convertir y guardar funcionan). No forma parte del informe de kendrick25.
- **Contenido de los documentos convertidos**: markitdown extrae el contenido
  tal como viene; archivos maliciosos podrían producir Markdown con enlaces o
  contenido inesperado, pero ese Markdown no se renderiza en la app.
- **Plataforma macOS**: congelada en v0.3.0, sin soporte activo ni pruebas desde
  v0.4.0.

---

## Trabajo relacionado (fuera del alcance de la auditoría)

Los issues [#24](https://github.com/YERCKEN/tomarkdown/issues/24),
[#25](https://github.com/YERCKEN/tomarkdown/issues/25) y
[#26](https://github.com/YERCKEN/tomarkdown/issues/26) son mejoras de robustez
iniciadas en el mismo ciclo pero no vinculadas a hallazgos de kendrick25.
