const numFmt = new Intl.NumberFormat("es-BO", { maximumFractionDigits: 0 });
const decFmt = new Intl.NumberFormat("es-BO", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const fxFmt = new Intl.NumberFormat("es-BO", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function fmtInt(n) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
  return numFmt.format(Math.round(Number(n)));
}

export function fmtDec(n) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
  return decFmt.format(Number(n));
}

export function fmtPct(n) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
  return `${decFmt.format(Number(n))}%`;
}

export function fmtUsd(n) {
  if (n === null || n === undefined || Number.isNaN(Number(n)) || Number(n) === 0) return "—";
  return `USD ${numFmt.format(Math.round(Number(n)))}`;
}

export function fmtUsdCompact(n) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
  const v = Number(n);
  if (v >= 1000) return `$${decFmt.format(v / 1000)}k`;
  return `$${numFmt.format(Math.round(v))}`;
}

export function fmtBob(n) {
  if (n === null || n === undefined || Number.isNaN(Number(n)) || Number(n) === 0) return "—";
  return `Bs ${numFmt.format(Math.round(Number(n)))}`;
}

export function fmtFx(n) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return "—";
  return `Bs ${fxFmt.format(Number(n))}`;
}

export function normText(str) {
  return String(str || "")
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .trim();
}

/**
 * Fallback for browsers without <dialog closedby="any"> support (Modern Web Guidance).
 */
export function bindDialogLightDismiss(dialog) {
  if (!dialog) return;
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    dialog.addEventListener("click", (event) => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      const inside =
        rect.top <= event.clientY &&
        event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX &&
        event.clientX <= rect.left + rect.width;
      if (!inside) dialog.close();
    });
  }
}

const esCollator = new Intl.Collator("es-BO", { numeric: true, sensitivity: "base" });

/**
 * Wire sortable table headers using Invoker Commands (`commandfor`/`command="--sort"`)
 * with progressive fallback click handlers, in-place DOM row reordering (`moveBefore`
 * with `appendChild` fallback), and `role="status"` announcements.
 */
export function initSortableTable(table, statusEl) {
  if (!table || !table.tHead || !table.tBodies[0]) return;
  if (table.dataset.sortBound === "true") return;
  table.dataset.sortBound = "true";

  const tbody = table.tBodies[0];

  function sortBy(button) {
    const th = button.closest("th");
    if (!th) return;
    const direction = th.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
    for (const header of table.tHead.rows[0].cells) {
      header.removeAttribute("aria-sort");
    }
    th.setAttribute("aria-sort", direction);

    const colIdx = th.cellIndex;
    const colType = th.dataset.type || "text";
    const factor = direction === "ascending" ? 1 : -1;
    const rows = [...tbody.rows];

    const keyed = rows.map((row) => {
      const cell = row.cells[colIdx];
      const raw = cell ? (cell.dataset.value ?? cell.textContent.trim()) : "";
      if (colType === "number") {
        const num = raw === "" || raw === "—" ? Number.NEGATIVE_INFINITY : Number(raw);
        return { row, val: Number.isNaN(num) ? Number.NEGATIVE_INFINITY : num };
      }
      return { row, val: String(raw) };
    });

    keyed.sort((a, b) => {
      if (colType === "number") {
        if (a.val === b.val) return 0;
        return factor * (a.val - b.val);
      }
      return factor * esCollator.compare(a.val, b.val);
    });

    const applyReorder = () => {
      for (const { row } of keyed) {
        if (typeof tbody.moveBefore === "function") {
          tbody.moveBefore(row, null);
        } else {
          tbody.appendChild(row);
        }
      }
    };

    applyReorder();

    if (statusEl) {
      const colName = button.dataset.label || button.textContent.trim();
      const dirWord = direction === "ascending" ? "ascendente" : "descendente";
      statusEl.textContent = `Tabla ordenada por ${colName}, orden ${dirWord}, ${rows.length} filas`;
    }
  }

  table.addEventListener("command", (event) => {
    if (event.command === "--sort" && event.source) {
      sortBy(event.source);
    }
  });

  if (!("commandForElement" in HTMLButtonElement.prototype)) {
    for (const button of table.tHead.querySelectorAll('button[command="--sort"]')) {
      button.addEventListener("click", () => sortBy(button));
    }
  }
}

export function setCell(tr, text, opts = {}) {
  const tag = opts.header ? "th" : "td";
  const el = document.createElement(tag);
  if (opts.header) el.setAttribute("scope", "row");
  if (opts.num) el.className = "num";
  if (opts.label) el.setAttribute("data-label", opts.label);
  if (opts.value !== undefined && opts.value !== null) {
    el.setAttribute("data-value", String(opts.value));
  }
  el.textContent = text;
  tr.append(el);
  return el;
}

export function createBarCell(value, maxVal, text, label) {
  const td = document.createElement("td");
  td.className = "num";
  td.setAttribute("data-label", label);
  td.setAttribute("data-value", String(value ?? 0));
  const wrap = document.createElement("div");
  wrap.className = "bar-inline";
  const span = document.createElement("span");
  span.textContent = text;
  const track = document.createElement("span");
  track.className = "bar-track";
  track.setAttribute("aria-hidden", "true");
  const fill = document.createElement("span");
  fill.className = "bar-fill";
  const pct = maxVal > 0 ? Math.max(0, Math.min(100, (Number(value || 0) / maxVal) * 100)) : 0;
  fill.style.width = `${pct.toFixed(1)}%`;
  track.append(fill);
  wrap.append(span, track);
  td.append(wrap);
  return td;
}
