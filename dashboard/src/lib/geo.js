import { geoMercator, geoPath } from "d3-geo";
import { scaleSequential } from "d3-scale";
import boliviaGeo from "../data/geo/bolivia_departments.json";

const PALETTES = {
  accent: ["#f2f5f7", "#c4d7e3", "#7fa8c0", "#3a7396", "#1d4e6e"],
  danger: ["#fbf2f0", "#eac3bc", "#d68c7f", "#c46555", "#b84a39"],
  ochre: ["#fcf7ee", "#f1dfb9", "#e0bc75", "#d09944", "#c27d2c"],
};

function interpolateRamp(stops, t) {
  const clamped = Math.max(0, Math.min(1, t));
  const scaled = clamped * (stops.length - 1);
  const idx = Math.min(stops.length - 2, Math.floor(scaled));
  const frac = scaled - idx;
  const parse = (hex) => [
    parseInt(hex.slice(1, 3), 16),
    parseInt(hex.slice(3, 5), 16),
    parseInt(hex.slice(5, 7), 16),
  ];
  const a = parse(stops[idx]);
  const b = parse(stops[idx + 1]);
  const r = Math.round(a[0] + (b[0] - a[0]) * frac);
  const g = Math.round(a[1] + (b[1] - a[1]) * frac);
  const bl = Math.round(a[2] + (b[2] - a[2]) * frac);
  return `rgb(${r}, ${g}, ${bl})`;
}

/**
 * Render an offline 9-department choropleth SVG map of Bolivia, optionally
 * overlaying binned listing density bubbles.
 */
export function renderBoliviaMap(container, deptRows, options = {}) {
  const {
    valueKey = "avisos",
    palette = "accent",
    formatVal = (v) => String(v ?? "—"),
    selectedCode = "",
    onSelect = null,
    onHover = null,
    cells = null,
    width = 480,
    height = 460,
  } = options;

  container.replaceChildren();

  const byCode = new Map(deptRows.map((d) => [d.sigla, d]));
  const vals = deptRows
    .map((d) => Number(d[valueKey]))
    .filter((v) => Number.isFinite(v) && v > 0);
  const maxVal = vals.length ? Math.max(...vals) : 1;
  const stops = PALETTES[palette] || PALETTES.accent;
  const colorScale = scaleSequential((t) => interpolateRamp(stops, t)).domain([0, maxVal]);

  const projection = geoMercator().fitExtent(
    [
      [20, 18],
      [width - 20, height - 18],
    ],
    boliviaGeo
  );
  const pathGen = geoPath(projection);

  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Mapa coroplético de Bolivia por departamento");

  const mapGroup = document.createElementNS(svgNS, "g");
  for (const ft of boliviaGeo.features) {
    const code = ft.properties.code;
    const name = ft.properties.name;
    const row = byCode.get(code);
    const val = row ? Number(row[valueKey]) : 0;
    const pathEl = document.createElementNS(svgNS, "path");
    pathEl.setAttribute("d", pathGen(ft) || "");
    pathEl.setAttribute("class", "map-dept");
    pathEl.setAttribute("fill", val > 0 ? colorScale(val) : "#f0efe9");
    pathEl.setAttribute("tabindex", "0");
    pathEl.setAttribute("role", "button");
    pathEl.setAttribute("aria-label", `${name}: ${formatVal(row?.[valueKey])}`);
    if (selectedCode && selectedCode === code) {
      pathEl.setAttribute("stroke", "#1c2126");
      pathEl.setAttribute("stroke-width", "2.4");
    }

    const titleEl = document.createElementNS(svgNS, "title");
    titleEl.textContent = `${name}: ${formatVal(row?.[valueKey])}`;
    pathEl.append(titleEl);

    if (onHover && row) {
      pathEl.addEventListener("mouseenter", () => onHover(row));
      pathEl.addEventListener("focus", () => onHover(row));
    }
    if (onSelect && row) {
      pathEl.addEventListener("click", () => onSelect(row));
      pathEl.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          onSelect(row);
        }
      });
    }
    mapGroup.append(pathEl);
  }
  svg.append(mapGroup);

  if (Array.isArray(cells) && cells.length > 0) {
    svg.classList.add("map-has-cells");
    const maxCell = Math.max(...cells.map((c) => c.avisos), 1);
    const cellGroup = document.createElementNS(svgNS, "g");
    cellGroup.setAttribute("pointer-events", "none");
    for (const c of cells) {
      const pt = projection([c.lon, c.lat]);
      if (!pt) continue;
      const circle = document.createElementNS(svgNS, "circle");
      const r = 2.2 + Math.sqrt(c.avisos / maxCell) * 14;
      circle.setAttribute("cx", pt[0].toFixed(1));
      circle.setAttribute("cy", pt[1].toFixed(1));
      circle.setAttribute("r", r.toFixed(1));
      circle.setAttribute("fill", "rgba(184, 74, 57, 0.36)");
      circle.setAttribute("stroke", "#b84a39");
      circle.setAttribute("stroke-width", "0.8");
      cellGroup.append(circle);
    }
    svg.append(cellGroup);
  }

  const labelGroup = document.createElementNS(svgNS, "g");
  for (const ft of boliviaGeo.features) {
    const { code, cx, cy } = ft.properties;
    const pt = projection([cx, cy]);
    if (!pt) continue;
    const row = byCode.get(code);
    const val = row ? Number(row[valueKey]) : 0;
    const ratio = maxVal > 0 ? val / maxVal : 0;
    const lightInk = ratio > 0.58;

    const txtCode = document.createElementNS(svgNS, "text");
    txtCode.setAttribute("x", pt[0].toFixed(1));
    txtCode.setAttribute("y", (pt[1] - 2).toFixed(1));
    txtCode.setAttribute("class", lightInk ? "map-label is-light" : "map-label");
    txtCode.textContent = code;

    const txtVal = document.createElementNS(svgNS, "text");
    txtVal.setAttribute("x", pt[0].toFixed(1));
    txtVal.setAttribute("y", (pt[1] + 12).toFixed(1));
    txtVal.setAttribute("class", lightInk ? "map-value is-light" : "map-value");
    txtVal.textContent = formatVal(row?.[valueKey]);

    labelGroup.append(txtCode, txtVal);
  }
  svg.append(labelGroup);
  container.append(svg);
}
