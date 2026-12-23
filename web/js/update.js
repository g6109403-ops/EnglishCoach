// Mise à jour intégrée : bouton dans la barre latérale et action partagée avec les Paramètres.
import { get, post } from './api.js';
import { $, confirmDialog, html, icon, mount, modal, toast } from './ui.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function checkUpdate(force = false) {
  const u = await get('/update' + (force ? '?refresh=1' : ''));
  const box = $('#update-box');
  if (!u.available || !u.installable) { box.innerHTML = ''; return u; }
  mount(box, html`<button class="btn primary block" id="update-btn" title="Version ${u.latest} disponible (installée : ${u.current})">
    ${icon('download', 16)} Mettre à jour</button><small>Version ${u.latest} disponible</small>`);
  $('#update-btn').onclick = () => installUpdate(u);
  return u;
}

export async function installUpdate(u) {
  if (!(await confirmDialog(`Installer la version ${u.latest} ?`,
    "L'application va redémarrer. Votre progression et votre clé API sont conservées, mais un exercice en cours serait interrompu.",
    { okLabel: 'Mettre à jour' }))) return;
  const m = modal(html`<div class="modal-head"><h2>Mise à jour en cours…</h2></div>
    <div class="row nowrap"><div class="spinner"></div><span class="muted">Ne fermez pas cette fenêtre, elle se rechargera toute seule.</span></div>`);
  let version;
  try { ({ version } = await post('/update/install')); }
  catch (e) { m.close(); toast(e.message, 'bad', 7000); return; }
  for (let i = 0; i < 80; i++) {
    await sleep(500);
    try { if ((await get('/health')).version === version) { location.reload(); return; } } catch { /* redémarrage */ }
  }
  mount(m.el, html`<div class="modal-head"><h2>Mise à jour installée</h2></div><p>Fermez cette fenêtre, puis relancez English Coach.</p>`);
}
