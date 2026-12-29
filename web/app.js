/**
 * ToMarkdown: interfaz.
 *
 * Todo el estado de la cola vive en el objeto `state`. El DOM se deriva de él;
 * nunca al revés. Lo único que se guarda en un elemento es el `data-id` que
 * necesita la delegación de eventos.
 *
 * La comunicación con Python va por el puente `js_api` de pywebview:
 *   - de JS a Python:  await pywebview.api.metodo(args)
 *   - de Python a JS:  window.toMarkdown.onEvent(payload)
 */

'use strict';

// --------------------------------------------------------------------- estado

const state = {
  /** @type {Array<Object>} entradas de archivo, en orden de llegada */
  files: [],
  /** true mientras el hilo de conversión está corriendo */
  running: false,
  /** archivos procesados de la cola actual */
  completed: 0,
  /** tamaño de la cola actual */
  total: 0,
  /** extensiones soportadas, las trae Python al arrancar */
  supported: [],
  /** true mientras «Guardar todo» tiene el diálogo abierto o está escribiendo */
  savingAll: false,
  /** pantalla modal abierta («Qué hace» o «Conectar a una IA»), o null */
  dialog: null,
  /** textos para conectar el servidor MCP, los arma Python */
  mcpSetup: null,
  /** por qué no sirve la última carpeta elegida, o cadena vacía */
  mcpFolderError: '',
  /** true mientras el portapapeles tiene archivos pegables (sondeo periódico) */
  clipboardHasFiles: false,
  /** ids de archivo (zips) con el árbol de contenido desplegado */
  expandedZips: new Set(),
};

const el = {
  headerCount: document.getElementById('header-count'),
  clear: document.getElementById('btn-clear'),
  dropFull: document.getElementById('drop-full'),
  dropSlim: document.getElementById('drop-slim'),
  browseFull: document.getElementById('btn-browse-full'),
  browseSlim: document.getElementById('btn-browse-slim'),
  formats: document.getElementById('formats-full'),
  notice: document.getElementById('notice'),
  noticeText: document.getElementById('notice-text'),
  queue: document.getElementById('queue'),
  progressRow: document.getElementById('progress-row'),
  progressFill: document.getElementById('progress-fill'),
  progressLabel: document.getElementById('progress-label'),
  saveAll: document.getElementById('btn-save-all'),
  convert: document.getElementById('btn-convert'),
  about: document.getElementById('about'),
  aboutBtn: document.getElementById('btn-about'),
  aboutClose: document.getElementById('btn-about-close'),
  aboutFormats: document.getElementById('about-formats'),
  aboutVersion: document.getElementById('about-version'),
  aboutPasteShortcut: document.getElementById('about-paste-shortcut'),
  linkAbout: document.getElementById('link-about'),
  connect: document.getElementById('connect'),
  connectBtn: document.getElementById('btn-connect'),
  connectClose: document.getElementById('btn-connect-close'),
  connectMissing: document.getElementById('connect-missing'),
  connectFolderBtn: document.getElementById('btn-connect-folder'),
  connectFolder: document.getElementById('connect-folder'),
  connectPrompt: document.getElementById('connect-prompt'),
  connectShare: document.getElementById('connect-share'),
  connectManualHint: document.getElementById('connect-manual-hint'),
  connectManualCopies: document.querySelectorAll('.connect-manual [data-copy]'),
  connectCommand: document.getElementById('connect-command'),
  connectConfig: document.getElementById('connect-config'),
  clipboardHint: document.getElementById('clipboard-hint'),
  iconTooltip: document.getElementById('icon-tooltip'),
};

// -------------------------------------------------------------------- helpers

/** Escapa texto que viene del sistema de archivos antes de inyectarlo. */
function esc(value) {
  return String(value ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
}

const numberFormat = new Intl.NumberFormat('es', { maximumFractionDigits: 1 });

/** Formatea bytes de forma corta y legible: 940 B, 180 KB, 2,4 MB. */
function formatSize(bytes) {
  if (!bytes) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${numberFormat.format(bytes / 1024 / 1024)} MB`;
  return `${numberFormat.format(bytes / 1024 / 1024 / 1024)} GB`;
}

/**
 * Parte un nombre en cabeza y cola para truncarlo AL MEDIO.
 * La cola nunca se recorta, así la extensión siempre queda visible.
 */
const TAIL_CHARS = 10;
function splitName(name) {
  if (name.length <= TAIL_CHARS + 6) return [name, ''];
  return [name.slice(0, -TAIL_CHARS), name.slice(-TAIL_CHARS)];
}

function find(id) {
  return state.files.find((file) => file.id === id);
}

/** Archivos que todavía tiene sentido convertir. */
function pendingFiles() {
  return state.files.filter((file) => file.status !== 'done');
}

function doneFiles() {
  return state.files.filter((file) => file.status === 'done');
}

// ---------------------------------------------------------------------- iconos
// El set vive en `icons.js`, que se carga antes que este archivo.

const ICON_OK = icon('check', 'size-3.5 shrink-0 text-ok');
const ICON_ERR = icon('x', 'size-3.5 shrink-0 text-danger');

/** Tamaño de icono de los botones chicos de la cola. */
const ROW_ICON = 'size-3.5 shrink-0';

/* El nombre del explorador cambia según el sistema, y el botón de revelar lo
   nombra en su tooltip. Se resuelve en JS y no en Python: es texto de interfaz,
   y el user agent del WebView ya distingue las dos plataformas. */
const REVEAL_LABEL = /Mac/i.test(navigator.userAgent)
  ? 'Mostrar en Finder'
  : 'Mostrar en el explorador';

/* Mismo criterio que `REVEAL_LABEL`: el atajo de pegar cambia de tecla según
   el sistema, y es texto de interfaz que no necesita ida y vuelta a Python. */
const IS_MAC = /Mac/i.test(navigator.userAgent);
const PASTE_SHORTCUT = IS_MAC ? '⌘V' : 'Ctrl+V';

// --------------------------------------------------------------------- render

/** Cache de nodos ya renderizados, para no recrear filas que no cambiaron. */
const rowCache = new Map();

/** Firma del árbol de un zip: si está desplegado, más el estado de cada archivo interno. */
function zipSignature(file) {
  if (!Array.isArray(file.zip_contents) || file.zip_contents.length === 0) return '';
  const expanded = state.expandedZips.has(file.id) ? '1' : '0';
  const members = file.zip_contents.map((member) => `${member.path}:${member.status}`).join(',');
  return `${expanded}:${members}`;
}

function rowSignature(file) {
  // El separador es NUL y no un espacio: `saved_to` es una ruta y puede traer
  // espacios, así que un espacio produciría firmas ambiguas. Va como escape
  // `\0` y no como byte crudo, que era invisible al editar el archivo.
  // `saving` es transitorio pero visible: sin él acá la fila reusa el nodo
  // viejo y el spinner no se dibuja nunca.
  const flags = [
    file.status,
    file.error ?? '',
    file.saved_to ?? '',
    file.saving ? '1' : '',
    zipSignature(file),
  ];
  return flags.join('\0');
}

/** Botón redondo de la fila, con estado de carga y nombre accesible. */
function rowButton({ action, id, iconName, label, loading }) {
  return `<button type="button" class="btn btn-ghost btn-sm btn-icon"
    data-action="${action}" data-id="${esc(id)}"
    aria-label="${esc(label)}"${loading ? ' data-loading aria-busy="true"' : ''}
    >${icon(iconName, ROW_ICON)}${spinnerMarkup(ROW_ICON)}</button>`;
}

/** Devuelve el HTML de la columna de estado según en qué va el archivo. */
function statusMarkup(file) {
  switch (file.status) {
    case 'converting':
      return `<span class="sweep-dot"></span>
        <span class="status-chip status-chip--converting">convirtiendo</span>`;

    // Guardado no es una etiqueta que informe un hecho consumado: es la puerta
    // al archivo en el disco.
    case 'done':
      return `<span class="status-chip status-chip--done">${ICON_OK}listo</span>${
        file.saved_to
          ? rowButton({
              action: 'reveal',
              id: file.id,
              iconName: 'folderOpen',
              label: REVEAL_LABEL,
              loading: false,
            })
          : ''
      }${rowButton({
        action: 'save',
        id: file.id,
        iconName: 'download',
        label: file.saved_to ? 'Guardar de nuevo' : 'Guardar como…',
        loading: Boolean(file.saving),
      })}`;

    case 'error':
      return `<span class="status-chip status-chip--error" title="${esc(file.error)}"
        >${ICON_ERR}<span class="truncate">${esc(file.error)}</span></span>`;

    case 'cancelled':
      return `<span class="status-chip status-chip--pending">cancelado</span>`;

    default:
      return `<span class="status-chip status-chip--pending">en espera</span>`;
  }
}

/**
 * Agrupa la lista plana `[{path, status}]` de un zip en un árbol de carpetas
 * y archivos, por segmentos de `/`. Carpetas primero, alfabético dentro de
 * cada nivel — igual que cualquier explorador de archivos.
 */
function buildZipTree(members) {
  const root = new Map();

  for (const member of members) {
    let level = root;
    const parts = member.path.split('/').filter(Boolean);

    parts.forEach((part, index) => {
      if (index === parts.length - 1) {
        level.set(`file:${part}`, { type: 'file', name: part, status: member.status });
        return;
      }
      const key = `dir:${part}`;
      if (!level.has(key)) level.set(key, { type: 'folder', name: part, children: new Map() });
      level = level.get(key).children;
    });
  }

  const sorted = (map) =>
    [...map.values()]
      .map((node) => (node.type === 'folder' ? { ...node, children: sorted(node.children) } : node))
      .sort((a, b) =>
        a.type === b.type ? a.name.localeCompare(b.name) : a.type === 'folder' ? -1 : 1,
      );

  return sorted(root);
}

const ZIP_STATUS_LABEL = {
  pending: 'en espera',
  done: 'listo',
  error: 'error',
  unsupported: 'no soportado',
};

function zipTreeNodeMarkup(node) {
  if (node.type === 'folder') {
    return `<li>
      <span class="zip-tree-row"
        >${icon('folder', 'size-3.5 shrink-0 text-ink-dim')}<span class="zip-tree-name text-[12.5px] text-ink-muted"
        >${esc(node.name)}</span></span
      ><ul class="zip-tree">${node.children.map(zipTreeNodeMarkup).join('')}</ul>
    </li>`;
  }

  return `<li>
    <span class="zip-tree-row"
      ><span class="zip-tree-name font-mono text-[12px] text-ink-muted">${esc(node.name)}</span
      ><span class="status-chip status-chip--${node.status}"
        >${esc(ZIP_STATUS_LABEL[node.status] ?? node.status)}</span
      ></span>
  </li>`;
}

function buildRow(file) {
  const [head, tail] = splitName(file.name);
  const row = document.createElement('li');
  row.className = 'border-b border-line-soft transition-colors duration-150';
  if (file.status === 'converting') row.classList.add('row-active');
  else if (file.status === 'done') row.classList.add('row-done');

  const hasZipTree = file.ext === 'zip' && Array.isArray(file.zip_contents) && file.zip_contents.length > 0;
  const expanded = hasZipTree && state.expandedZips.has(file.id);

  const toggleButton = hasZipTree
    ? `<button type="button" class="btn btn-ghost btn-sm btn-icon zip-tree-toggle${expanded ? ' is-expanded' : ''}"
        data-action="toggle-zip" data-id="${esc(file.id)}"
        aria-label="${expanded ? 'Contraer el contenido del zip' : 'Ver el contenido del zip'}"
        aria-expanded="${expanded}"
        >${icon('chevronRight', ROW_ICON)}</button>`
    : '';

  row.innerHTML = `
    <div class="flex items-center gap-3 px-5 py-2.5">
      ${toggleButton}
      <span class="ext-badge">${esc(file.ext)}</span>
      <span class="filename min-w-0 flex-1 text-[13px] text-ink" title="${esc(file.name)}"
        ><span class="filename-head">${esc(head)}</span
        ><span class="filename-tail">${esc(tail)}</span></span>
      <span class="w-16 shrink-0 text-right font-mono text-[11.5px] text-ink-dim tabular-nums"
        >${esc(formatSize(file.size_bytes))}</span>
      <span class="flex w-44 shrink-0 items-center justify-end gap-2 overflow-hidden"
        >${statusMarkup(file)}</span>
    </div>${
      hasZipTree
        ? `<ul class="zip-tree zip-tree-root pb-2.5"${expanded ? '' : ' hidden'}
            >${buildZipTree(file.zip_contents).map(zipTreeNodeMarkup).join('')}</ul>`
        : ''
    }`;

  return row;
}

function renderQueue() {
  const hasFiles = state.files.length > 0;
  el.queue.hidden = !hasFiles;
  el.dropFull.hidden = hasFiles;
  el.dropSlim.hidden = !hasFiles;

  if (!hasFiles) {
    rowCache.clear();
    el.queue.replaceChildren();
    return;
  }

  const seen = new Set();
  const nodes = state.files.map((file) => {
    seen.add(file.id);
    const signature = rowSignature(file);
    const cached = rowCache.get(file.id);

    // Reusar el nodo evita que el barrido de la fila activa se reinicie en
    // cada evento de progreso de la cola.
    if (cached && cached.signature === signature) return cached.node;

    const node = buildRow(file);
    rowCache.set(file.id, { signature, node });
    return node;
  });

  for (const id of rowCache.keys()) {
    if (!seen.has(id)) rowCache.delete(id);
  }

  el.queue.replaceChildren(...nodes);
}

function renderControls() {
  const count = state.files.length;
  const ready = doneFiles().length;

  el.headerCount.textContent = count === 0 ? '' : count === 1 ? '1 archivo' : `${count} archivos`;
  el.clear.disabled = count === 0 || state.running;
  el.saveAll.disabled = ready === 0 || state.running;

  // `className` se reasigna entero, así que el contenido también se rehace acá:
  // si el icono quedara solo en el HTML, el primer render lo borraría.
  if (state.running) {
    el.convert.className = 'btn btn-ghost';
    el.convert.innerHTML = `${icon('x')}Cancelar`;
    el.convert.disabled = false;
  } else {
    el.convert.className = 'btn btn-primary';
    el.convert.innerHTML = `${icon('arrowRight')}Convertir`;
    el.convert.disabled = pendingFiles().length === 0;
  }

  // `aria-busy` es enumerado: quiere "true"/"false", no un atributo vacío.
  el.saveAll.toggleAttribute('data-loading', state.savingAll);
  el.saveAll.setAttribute('aria-busy', String(state.savingAll));

  el.progressRow.hidden = state.total === 0;
  if (state.total > 0) {
    const ratio = Math.min(1, state.completed / state.total);
    el.progressFill.style.width = `${ratio * 100}%`;
    el.progressLabel.textContent = `${state.completed} de ${state.total}`;
  }
}

function render() {
  renderQueue();
  renderControls();
}

// --------------------------------------------------------------------- avisos

let noticeTimer = null;

function showNotice(text) {
  el.noticeText.textContent = text;
  el.notice.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => {
    el.notice.hidden = true;
  }, 8000);
}

/** Enumera hasta 3 nombres y resume el resto: «a, b, c y 2 más». */
function nameList(names) {
  const head = names.slice(0, 3).join(', ');
  const rest = names.length > 3 ? ` y ${names.length - 3} más` : '';
  return `${head}${rest}`;
}

/**
 * Aviso de lo que quedó afuera al soltar o elegir archivos. `names` son
 * archivos con formato no soportado; `folders` son carpetas (que no se
 * convierten). Cualquiera de los dos puede venir vacío o ausente.
 */
function reportRejected(names, folders) {
  const parts = [];

  if (folders && folders.length > 0) {
    const plural = folders.length === 1 ? 'Esta carpeta no' : 'Estas carpetas no';
    parts.push(`${plural} se puede convertir: ${nameList(folders)}. Soltá los archivos que tiene adentro.`);
  }

  if (names && names.length > 0) {
    const plural = names.length === 1 ? 'Este formato no' : 'Estos formatos no';
    parts.push(
      `${plural} se puede convertir: ${nameList(names)}. Formatos admitidos: ${state.supported.join(', ')}.`,
    );
  }

  if (parts.length > 0) showNotice(parts.join(' '));
}

// ------------------------------------------------------- eventos desde Python

/**
 * Punto de entrada de los eventos que empuja `queue_runner.py` con `run_js`.
 * Se define antes de cualquier llamada para que nunca llegue un evento a un
 * objeto inexistente.
 */
window.toMarkdown = {
  onEvent(payload) {
    switch (payload.event) {
      case 'files:added':
        addFiles(payload.files);
        return;

      case 'files:rejected':
        reportRejected(payload.names, payload.folders);
        return;

      case 'queue:start':
        state.running = true;
        state.total = payload.total;
        state.completed = 0;
        break;

      case 'item:start': {
        const file = find(payload.id);
        if (file) {
          file.status = 'converting';
          file.error = null;
        }
        break;
      }

      case 'item:done': {
        const file = find(payload.id);
        if (file) {
          file.status = 'done';
          file.error = null;
          // Reconciliado del lado Python: pending pasa a done/error según si
          // el archivo apareció de verdad en el resultado del zip.
          if (payload.zip_contents) file.zip_contents = payload.zip_contents;
        }
        break;
      }

      case 'item:error': {
        const file = find(payload.id);
        if (file) {
          file.status = 'error';
          file.error = payload.error;
          if (payload.zip_contents) file.zip_contents = payload.zip_contents;
        }
        break;
      }

      case 'queue:progress':
        state.completed = payload.completed;
        state.total = payload.total;
        break;

      case 'queue:done':
        state.running = false;
        // El runner ya marcó los pendientes como cancelados en su store;
        // el front alinea el suyo. El archivo en curso alcanza a terminar, así
        // que a esta altura ya no queda ninguno en `converting`.
        if (payload.cancelled > 0) {
          for (const file of state.files) {
            if (file.status === 'pending' || file.status === 'converting') {
              file.status = 'cancelled';
            }
          }
        }
        break;

      case 'save:error':
        showNotice(payload.error);
        return;

      default:
        return;
    }

    render();
  },
};

// ------------------------------------------------------------------- acciones

function addFiles(entries) {
  if (!entries || entries.length === 0) return;
  state.files.push(...entries);
  render();
}

async function browse() {
  try {
    addFiles(await window.pywebview.api.pick_files());
  } catch (error) {
    showNotice('No se pudo abrir el selector de archivos');
    console.error(error);
  }
}

/** Pega los archivos copiados en el portapapeles del sistema, si hay alguno. */
async function pasteFiles() {
  try {
    addFiles(await window.pywebview.api.paste_files());
  } catch (error) {
    showNotice('No se pudo leer el portapapeles');
    console.error(error);
  }
}

async function convertOrCancel() {
  if (state.running) {
    await window.pywebview.api.cancel_conversion();
    return;
  }

  const ids = pendingFiles().map((file) => file.id);
  if (ids.length === 0) return;

  // Optimismo mínimo: el botón cambia ya, el resto lo dictan los eventos.
  state.running = true;
  state.total = ids.length;
  state.completed = 0;
  for (const file of pendingFiles()) {
    file.status = 'pending';
    file.error = null;
  }
  render();

  await window.pywebview.api.start_conversion(ids);
}

async function saveOne(id) {
  const file = find(id);
  if (!file || file.saving) return;

  // El diálogo nativo bloquea del lado de Python, no acá: sin esta marca la
  // fila se queda muda todo el tiempo que el usuario pasa eligiendo carpeta.
  file.saving = true;
  render();

  try {
    const path = await window.pywebview.api.save_one(id);
    if (path) file.saved_to = path;
  } finally {
    file.saving = false;
    render();
  }
}

/** Abre el explorador del sistema con el `.md` ya guardado seleccionado. */
async function reveal(id) {
  await window.pywebview.api.reveal(id);
}

async function saveAll() {
  if (state.savingAll) return;

  const ids = doneFiles().map((file) => file.id);
  if (ids.length === 0) return;

  state.savingAll = true;
  render();

  let result;
  try {
    result = await window.pywebview.api.save_all(ids);
  } finally {
    state.savingAll = false;
    render();
  }

  if (!result || !result.folder) return;

  // `saved` trae la ruta real de cada archivo. Guardar la carpeta en su lugar
  // dejaba al front con un dato que no sirve para revelar ni para el tooltip.
  const saved = result.saved || {};
  for (const file of doneFiles()) {
    if (saved[file.id]) file.saved_to = saved[file.id];
  }
  render();

  const written = result.written === 1 ? '1 archivo' : `${result.written} archivos`;
  if (result.failed && result.failed.length > 0) {
    showNotice(`Se guardaron ${written}. No se pudo escribir: ${result.failed.join(', ')}.`);
  } else {
    showNotice(`Se guardaron ${written} en ${result.folder}`);
  }
}

async function clearQueue() {
  await window.pywebview.api.clear();
  state.files = [];
  state.running = false;
  state.completed = 0;
  state.total = 0;
  state.expandedZips.clear();
  el.notice.hidden = true;
  render();
}

// ------------------------------------------------------- hint de pegar

/** Zonas de arrastre, las dos: la de estado vacío y la franja delgada. */
const DROP_ZONES = [el.dropFull, el.dropSlim];

function isPointInRect(x, y, rect) {
  return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
}

/** La zona de arrastre visible que el cursor está pisando ahora mismo, o `null`. */
function zoneUnderCursor(x, y) {
  for (const zone of DROP_ZONES) {
    if (!zone.hidden && isPointInRect(x, y, zone.getBoundingClientRect())) return zone;
  }
  return null;
}

/**
 * El hint y el spotlight son la promesa de "acá también podés pegar": solo
 * tienen sentido sobre una zona de arrastre, no sueltos en cualquier parte de
 * la ventana. Se throttlean con requestAnimationFrame: `mousemove` dispara
 * muchas más veces por segundo de las que hace falta pintar.
 */
let hintFrame = null;

function moveClipboardHint(event) {
  if (hintFrame !== null) return;
  hintFrame = requestAnimationFrame(() => {
    hintFrame = null;
    const zone = state.clipboardHasFiles ? zoneUnderCursor(event.clientX, event.clientY) : null;

    el.clipboardHint.hidden = !zone;
    if (zone) {
      el.clipboardHint.style.transform = `translate3d(${event.clientX + 14}px, ${event.clientY + 14}px, 0)`;
    }

    for (const dropZone of DROP_ZONES) {
      dropZone.classList.toggle('clipboard-glow-active', dropZone === zone);
      if (dropZone !== zone) continue;
      const rect = dropZone.getBoundingClientRect();
      dropZone.style.setProperty('--spot-x', `${((event.clientX - rect.left) / rect.width) * 100}%`);
      dropZone.style.setProperty('--spot-y', `${((event.clientY - rect.top) / rect.height) * 100}%`);
    }
  });
}

/** Nada de hint ni spotlight pegados afuera: sin más `mousemove` que los
    recalcule, hay que apagarlos a mano. */
function hideClipboardHint() {
  el.clipboardHint.hidden = true;
  for (const zone of DROP_ZONES) zone.classList.remove('clipboard-glow-active');
}

function setClipboardHasFiles(hasFiles) {
  if (hasFiles === state.clipboardHasFiles) return;
  state.clipboardHasFiles = hasFiles;
  if (!hasFiles) hideClipboardHint();
}

document.addEventListener('mousemove', moveClipboardHint);
// `mouseleave` en `documentElement` (no en `document`) es lo que de verdad
// dispara al salir de la ventana: en `document` no burbujea igual. `blur` es
// el respaldo para cuando el cursor se queda quieto y otra ventana toma foco.
document.documentElement.addEventListener('mouseleave', hideClipboardHint);
window.addEventListener('blur', hideClipboardHint);
el.clipboardHint.textContent = `${PASTE_SHORTCUT} para pegar`;

/* Sondeo liviano en vez de un hilo de Python empujando eventos: es el mismo
   patrón que cualquier otra llamada a pywebview.api.*, no suma un segundo
   modelo de hilo a la app. Se detiene mientras la pantalla de ayuda tapa la
   ventana, para no pedir nada de más. */
setInterval(async () => {
  if (state.dialog) return;
  try {
    setClipboardHasFiles(await window.pywebview.api.clipboard_has_files());
  } catch {
    // Un fallo del sondeo no es visible para el usuario: el hint simplemente
    // no aparece, pegar con el atajo sigue intentándolo igual.
  }
}, 600);

// ---------------------------------------------------- tooltips de ícono

/**
 * Tooltip visual para los botones icon-only. Reusa el `aria-label` que ya
 * tiene cada uno (accesibilidad, no es texto nuevo), así que no hace falta
 * duplicar la etiqueta en el HTML. No es el `title` nativo del navegador: en
 * un WebView embebido su aparición y demora son inconsistentes entre
 * plataformas, y esto se ve igual en las tres.
 *
 * Delegado a nivel documento (no un listener por botón): las filas de la cola
 * se recrean en cada render, un listener atado a un botón puntual se perdería
 * apenas esa fila se re-renderiza.
 */
function positionIconTooltip(button) {
  const tooltip = el.iconTooltip;
  tooltip.textContent = button.getAttribute('aria-label') || '';
  tooltip.hidden = false;

  // El ancho recién existe una vez visible, por eso se mide después de sacarle
  // el hidden y no antes.
  const buttonRect = button.getBoundingClientRect();
  const tooltipRect = tooltip.getBoundingClientRect();
  const margin = 6;
  const centered = buttonRect.left + buttonRect.width / 2 - tooltipRect.width / 2;
  // Clampeado al viewport: sin esto, el tooltip de un ícono pegado a una
  // esquina (como «Limpiar la cola») se corta contra el borde de la ventana,
  // que tiene `overflow: hidden`.
  const left = Math.max(
    margin,
    Math.min(centered, window.innerWidth - tooltipRect.width - margin),
  );

  tooltip.style.transform = `translate3d(${left}px, ${buttonRect.bottom + 8}px, 0)`;
}

function hideIconTooltip() {
  el.iconTooltip.hidden = true;
}

document.addEventListener('mouseover', (event) => {
  const button = event.target.closest('.btn-icon[aria-label]');
  if (button) positionIconTooltip(button);
});

document.addEventListener('mouseout', (event) => {
  const button = event.target.closest('.btn-icon[aria-label]');
  if (button && !button.contains(event.relatedTarget)) hideIconTooltip();
});

document.addEventListener('focusin', (event) => {
  const button = event.target.closest('.btn-icon[aria-label]');
  if (button) positionIconTooltip(button);
});

document.addEventListener('focusout', (event) => {
  if (event.target.closest('.btn-icon[aria-label]')) hideIconTooltip();
});

// Click (o el propio re-render de la fila) puede dejar el tooltip apuntando a
// un botón que ya no está: más simple ocultarlo siempre que se hace clic.
document.addEventListener('click', hideIconTooltip);

// ------------------------------------------ pantallas «qué hace» y «conectar»

function openDialog(dialog, opener) {
  if (state.dialog) return;
  state.dialog = dialog;
  dialogOpener = opener;
  dialog.hidden = false;
  // Foco a la tarjeta: es scrolleable, así el teclado puede recorrer el texto.
  dialog.querySelector('.about-card').focus();
}

/** Botón al que vuelve el foco al cerrar, para que no se pierda en el body. */
let dialogOpener = null;

function closeDialog() {
  if (!state.dialog) return;
  state.dialog.hidden = true;
  state.dialog = null;
  dialogOpener.focus();
}

function openAbout() {
  openDialog(el.about, el.aboutBtn);
}

/**
 * Cicla el foco dentro del overlay con Tab / Shift+Tab: sin esto el foco se
 * escapa a la ventana de atrás, que está tapada.
 */
function trapDialogFocus(event) {
  if (event.key !== 'Tab') return;
  const dialog = state.dialog;
  // Un botón deshabilitado o dentro de un <details> cerrado no se puede enfocar.
  const focusable = '[tabindex="0"], button:not(:disabled), summary';
  const nodes = [...dialog.querySelectorAll(focusable)].filter((node) => node.checkVisibility());
  if (nodes.length === 0) return;

  const first = nodes[0];
  const last = nodes[nodes.length - 1];
  const active = document.activeElement;

  // Si el foco se escapó de la tarjeta (p. ej. un click en el texto), se vuelve.
  if (!dialog.contains(active)) {
    event.preventDefault();
    first.focus();
  } else if (event.shiftKey && active === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}

/** Los textos los arma Python (`app/mcp_setup.py`): acá solo se muestran. */
function renderConnect() {
  const setup = state.mcpSetup;
  el.connectMissing.hidden = setup.included;
  el.connectFolder.textContent = state.mcpFolderError || setup.folder || 'ninguna elegida';
  el.connectFolder.classList.toggle('text-danger', Boolean(state.mcpFolderError));
  el.connectPrompt.textContent = setup.prompt;
  el.connectCommand.textContent = setup.command;
  el.connectConfig.textContent = setup.config;
  el.connectShare.textContent = setup.share_prompt;
  // Sin carpeta, el comando lleva una ruta de ejemplo que no funcionaría.
  el.connectManualHint.hidden = Boolean(setup.folder);
  for (const button of el.connectManualCopies) button.disabled = !setup.folder;
}

async function openConnect() {
  if (!state.mcpSetup) state.mcpSetup = await window.pywebview.api.get_mcp_setup();
  renderConnect();
  openDialog(el.connect, el.connectBtn);
}

async function pickConnectFolder() {
  el.connectFolderBtn.disabled = true;
  try {
    const setup = await window.pywebview.api.pick_mcp_folder();
    if (!setup) return;
    state.mcpFolderError = setup.error || '';
    if (!setup.error) state.mcpSetup = setup;
    renderConnect();
  } finally {
    el.connectFolderBtn.disabled = false;
  }
}

const COPIED_MS = 2000;

/** Copia el texto del bloque que nombra `data-copy` y lo confirma en el botón. */
async function copyBlock(button) {
  const label = button.querySelector('span');
  const original = label.dataset.label || label.textContent;
  label.dataset.label = original;
  const source = document.getElementById(button.dataset.copy);
  try {
    await navigator.clipboard.writeText(source.textContent);
    label.textContent = 'Copiado';
  } catch {
    // Sin permiso de portapapeles: se deja seleccionado para copiarlo a mano.
    source.hidden = false;
    window.getSelection().selectAllChildren(source);
    label.textContent = `Pulsa ${IS_MAC ? '⌘C' : 'Ctrl+C'}`;
  }
  clearTimeout(button.copyTimer);
  button.copyTimer = setTimeout(() => {
    label.textContent = original;
  }, COPIED_MS);
}

// --------------------------------------------------------------------- enlace

el.browseFull.addEventListener('click', browse);
el.browseSlim.addEventListener('click', browse);
el.convert.addEventListener('click', convertOrCancel);
el.saveAll.addEventListener('click', saveAll);
el.clear.addEventListener('click', clearQueue);

el.aboutBtn.addEventListener('click', openAbout);
el.linkAbout.addEventListener('click', openAbout);
el.connectBtn.addEventListener('click', openConnect);
el.connectFolderBtn.addEventListener('click', pickConnectFolder);
el.connect.addEventListener('click', (event) => {
  const button = event.target.closest('[data-copy]');
  if (button) copyBlock(button);
});
el.aboutClose.addEventListener('click', closeDialog);
el.connectClose.addEventListener('click', closeDialog);
for (const dialog of [el.about, el.connect]) {
  dialog.addEventListener('click', (event) => {
    // Click en el fondo (no dentro de la tarjeta) cierra.
    if (event.target === dialog) closeDialog();
  });
}

document.addEventListener('keydown', (event) => {
  if (state.dialog) {
    if (event.key === 'Escape') closeDialog();
    else trapDialogFocus(event);
    return;
  }

  const isPaste = (IS_MAC ? event.metaKey : event.ctrlKey) && event.key.toLowerCase() === 'v';
  if (isPaste) pasteFiles();
});

// Punto de entrada por si un menú nativo quiere abrir la pantalla.
window.toMarkdown.openAbout = openAbout;

/** Despliega o contrae el árbol de contenido de un zip. */
function toggleZipTree(id) {
  if (state.expandedZips.has(id)) state.expandedZips.delete(id);
  else state.expandedZips.add(id);
  render();
}

el.queue.addEventListener('click', (event) => {
  const button = event.target.closest('[data-action]');
  if (!button) return;

  if (button.dataset.action === 'save') saveOne(button.dataset.id);
  else if (button.dataset.action === 'reveal') reveal(button.dataset.id);
  else if (button.dataset.action === 'toggle-zip') toggleZipTree(button.dataset.id);
});

/*
 * Arrastre. Las rutas reales las entrega pywebview del lado Python
 * (`pywebviewFullPath`); acá solo se maneja el resaltado visual.
 *
 * El preventDefault de dragover es obligatorio: sin él el WebView abre el
 * archivo soltado y el usuario se sale de la aplicación. pywebview ya lo hace
 * en su handler, esto es el cinturón además de los tirantes.
 */
let dragDepth = 0;

function highlightDrop(active) {
  for (const zone of [el.dropFull, el.dropSlim]) {
    // El punteado ya no es un `border`, lo dibuja una máscara SVG: el color va
    // por la variable que lee `.dashed-zone::before`.
    zone.classList.toggle('is-dragging', active);
    zone.classList.toggle('bg-primary-dim', active);
  }
}

document.addEventListener('dragover', (event) => event.preventDefault());

document.addEventListener('dragenter', (event) => {
  event.preventDefault();
  dragDepth += 1;
  highlightDrop(true);
});

document.addEventListener('dragleave', () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) highlightDrop(false);
});

document.addEventListener('drop', (event) => {
  event.preventDefault();
  dragDepth = 0;
  highlightDrop(false);
});

// -------------------------------------------------------------------- arranque

async function init() {
  // Antes del primer render: los botones estáticos del HTML declaran su icono
  // con `data-icon` y es acá donde reciben el SVG.
  hydrateIcons();

  const [info, supported] = await Promise.all([
    window.pywebview.api.get_app_info(),
    window.pywebview.api.get_supported_extensions(),
  ]);

  state.supported = supported;
  const formatsText = supported.join(' · ');
  el.formats.textContent = formatsText;
  el.aboutFormats.textContent = formatsText;
  el.aboutVersion.textContent = `v${info.version}`;
  el.aboutPasteShortcut.textContent = PASTE_SHORTCUT;

  render();
}

// pywebview inyecta `window.pywebview.api` y luego dispara `pywebviewready`.
// Si el puente ya estaba listo cuando corre este script, el evento no vuelve.
if (window.pywebview && window.pywebview.api) {
  init();
} else {
  window.addEventListener('pywebviewready', init, { once: true });
}
