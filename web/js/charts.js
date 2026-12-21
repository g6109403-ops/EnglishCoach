// Graphiques SVG légers (une seule série, couleur --series-1), avec infobulles au survol
// et une vue tableau accessible.
import { esc, html, raw } from './ui.js';

const NS = 'http://www.w3.org/2000/svg';

function tipEl(container) {
  let t = container.querySelector('.chart-tip');
  if (!t) { t = document.createElement('div'); t.className = 'chart-tip'; t.hidden = true; container.appendChild(t); }
  return t;
}
function showTip(container, x, y, strong, label) {
  const t = tipEl(container);
  t.innerHTML = '';
  const b = document.createElement('b'); b.textContent = strong;
  const s = document.createElement('span'); s.textContent = label;
  t.append(b, s);
  const w = container.clientWidth;
  t.style.left = Math.max(60, Math.min(w - 60, x)) + 'px';
  t.style.top = y + 'px';
  t.hidden = false;
}
const hideTip = (c) => { const t = c.querySelector('.chart-tip'); if (t) t.hidden = true; };

// Maximum « rond » divisible en `ticks` graduations régulières (ex. 0 / 1 / 2 / 3).
function niceMax(v, ticks = 3) {
  if (v <= 0) return ticks;
  const raw = v / ticks;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 5, 10]) if (m * p >= raw) return m * p * ticks;
  return 10 * p * ticks;
}

/** Histogramme vertical. data = [{label, value, tip}] */
export function barChart(container, data, { height = 180, format = (v) => String(v), unit = '', yTicks = 3, labelEvery = 1 } = {}) {
  container.classList.add('chart');
  container.innerHTML = '';
  const W = Math.max(280, container.clientWidth || 600);
  const H = height, padL = 34, padB = 22, padT = 8, padR = 4;
  const max = niceMax(Math.max(...data.map((d) => d.value || 0), 0), yTicks);
  const innerW = W - padL - padR, innerH = H - padT - padB;
  const slot = innerW / data.length;
  const bw = Math.max(3, Math.min(28, slot - 2));
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('height', H);
  svg.setAttribute('role', 'img');
  let s = '<g class="grid axis">';
  for (let i = 0; i <= yTicks; i++) {
    const v = (max / yTicks) * i;
    const y = padT + innerH - (v / max) * innerH;
    if (i > 0) s += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}"/>`;
    s += `<text x="${padL - 6}" y="${y + 4}" text-anchor="end">${esc(format(v))}</text>`;
  }
  s += '</g>';
  s += `<line class="baseline" x1="${padL}" x2="${W - padR}" y1="${padT + innerH}" y2="${padT + innerH}"/>`;
  s += '<g class="axis">';
  data.forEach((d, i) => {
    if (i % labelEvery === 0 || i === data.length - 1) {
      s += `<text x="${padL + slot * i + slot / 2}" y="${H - 5}" text-anchor="middle">${esc(d.label)}</text>`;
    }
  });
  s += '</g><g>';
  data.forEach((d, i) => {
    const v = d.value || 0;
    const h = (v / max) * innerH;
    const x = padL + slot * i + (slot - bw) / 2;
    const y = padT + innerH - h;
    const r = Math.min(4, bw / 2, h);
    // barre arrondie en haut, ancrée à la ligne de base
    if (h > 0) {
      s += `<path class="mark" data-i="${i}" d="M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + bw - r} Q${x + bw},${y} ${x + bw},${y + r} V${y + h} Z"/>`;
    }
    s += `<rect class="hit" data-i="${i}" x="${padL + slot * i}" y="${padT}" width="${slot}" height="${innerH}" tabindex="-1"/>`;
  });
  s += '</g>';
  svg.innerHTML = s;
  container.appendChild(svg);
  svg.addEventListener('pointermove', (e) => {
    const t = e.target.closest('[data-i]');
    if (!t) return hideTip(container);
    const i = +t.dataset.i;
    const d = data[i];
    const rect = svg.getBoundingClientRect();
    const scale = rect.width / W;
    const v = d.value || 0;
    const x = (padL + slot * i + slot / 2) * scale;
    const y = (padT + innerH - (v / max) * innerH) * scale;
    svg.querySelectorAll('.mark').forEach((m) => m.classList.toggle('hot', +m.dataset.i === i));
    showTip(container, x, y, format(v) + (unit ? ' ' + unit : ''), d.tip || d.label);
  });
  svg.addEventListener('pointerleave', () => { hideTip(container); svg.querySelectorAll('.mark.hot').forEach((m) => m.classList.remove('hot')); });
}

/** Courbe avec réticule. points = [{label, value|null, tip}] ; valeurs entre 0 et yMax. */
export function lineChart(container, points, { height = 180, yMax = 1, format = (v) => Math.round(v * 100) + ' %', yTicks = 4, labelEvery = 5 } = {}) {
  container.classList.add('chart');
  container.innerHTML = '';
  const W = Math.max(280, container.clientWidth || 600);
  const H = height, padL = 40, padB = 22, padT = 10, padR = 8;
  const innerW = W - padL - padR, innerH = H - padT - padB;
  const n = points.length;
  const xAt = (i) => padL + (n === 1 ? innerW / 2 : (innerW * i) / (n - 1));
  const yAt = (v) => padT + innerH - (v / yMax) * innerH;
  let s = '<g class="grid axis">';
  for (let i = 0; i <= yTicks; i++) {
    const v = (yMax / yTicks) * i;
    const y = yAt(v);
    if (i > 0) s += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}"/>`;
    s += `<text x="${padL - 6}" y="${y + 4}" text-anchor="end">${esc(format(v))}</text>`;
  }
  s += `</g><line class="baseline" x1="${padL}" x2="${W - padR}" y1="${padT + innerH}" y2="${padT + innerH}"/><g class="axis">`;
  points.forEach((p, i) => { if (i % labelEvery === 0 || i === n - 1) s += `<text x="${xAt(i)}" y="${H - 5}" text-anchor="middle">${esc(p.label)}</text>`; });
  s += '</g>';
  // segments continus (les jours sans donnée coupent la courbe)
  let d = '', area = '', seg = [];
  const flush = () => {
    if (!seg.length) return;
    d += seg.map((q, k) => `${k ? 'L' : 'M'}${q[0]},${q[1]}`).join(' ') + ' ';
    if (seg.length > 1) area += `M${seg[0][0]},${padT + innerH} ` + seg.map((q) => `L${q[0]},${q[1]}`).join(' ') + ` L${seg[seg.length - 1][0]},${padT + innerH} Z `;
    seg = [];
  };
  points.forEach((p, i) => { if (p.value == null) flush(); else seg.push([xAt(i), yAt(p.value)]); });
  flush();
  s += `<path class="area-path" d="${area}"/><path class="line-path" d="${d}"/>`;
  points.forEach((p, i) => { if (p.value != null) s += `<circle class="dot" cx="${xAt(i)}" cy="${yAt(p.value)}" r="4"/>`; });
  s += `<line class="crosshair" x1="0" x2="0" y1="${padT}" y2="${padT + innerH}" visibility="hidden"/>`;
  s += `<rect class="hit" x="${padL}" y="${padT}" width="${innerW}" height="${innerH}"/>`;
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('height', H);
  svg.innerHTML = s;
  container.appendChild(svg);
  const cross = svg.querySelector('.crosshair');
  svg.addEventListener('pointermove', (e) => {
    const rect = svg.getBoundingClientRect();
    const scale = rect.width / W;
    const x = (e.clientX - rect.left) / scale;
    let i = Math.round(((x - padL) / innerW) * (n - 1));
    i = Math.max(0, Math.min(n - 1, i));
    const p = points[i];
    cross.setAttribute('x1', xAt(i)); cross.setAttribute('x2', xAt(i)); cross.setAttribute('visibility', 'visible');
    showTip(container, xAt(i) * scale, (p.value != null ? yAt(p.value) : padT + innerH / 2) * scale,
      p.value != null ? format(p.value) : 'Aucune donnée', p.tip || p.label);
  });
  svg.addEventListener('pointerleave', () => { hideTip(container); cross.setAttribute('visibility', 'hidden'); });
}

/** Barres horizontales (valeurs 0..1). rows = [{label, value|null, n}] */
export function hbars(rows) {
  return rows.map((r) => html`<div class="hbar" title="${r.n != null ? r.n + ' réponses' : ''}">
    <span>${r.label}</span>
    <div class="track"><div class="fill" style="width:${r.value == null ? 0 : Math.round(r.value * 100)}%"></div></div>
    <span class="v">${r.value == null ? raw('<span class="nodata">—</span>') : Math.round(r.value * 100) + ' %'}</span>
  </div>`);
}

/** Anneau de progression (objectif du jour). */
export function ring(value, { size = 112, stroke = 10, color = 'var(--accent)' } = {}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(1, value));
  return raw(`<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="var(--surface-3)" stroke-width="${stroke}"/>
    <circle cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke="${v >= 1 ? 'var(--good)' : color}" stroke-width="${stroke}" ${v <= 0 ? 'visibility="hidden"' : ''}
      stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - v)}" style="transition:stroke-dashoffset .8s cubic-bezier(.2,.7,.2,1)"/></svg>`);
}

/** Tableau de données (alternative accessible aux graphiques). */
export function dataTable(headers, rows) {
  return html`<div class="table-wrap"><table class="table"><thead><tr>${headers.map((h) => html`<th>${h}</th>`)}</tr></thead>
    <tbody>${rows.map((r) => html`<tr>${r.map((c, i) => html`<td class="${i ? 'num' : ''}">${c}</td>`)}</tr>`)}</tbody></table></div>`;
}
