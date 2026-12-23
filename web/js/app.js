// Point d'entrée de l'interface : navigation, thème, état global, suivi du temps d'étude.
import { get, post } from './api.js';
import { $, esc, errorBox, html, icon, mount, raw } from './ui.js';
import { setSpeechPrefs } from './speech.js';
import { checkUpdate } from './update.js';

const NAV = [
  { href: '#/dashboard', icon: 'home', label: 'Accueil' },
  { href: '#/path', icon: 'path', label: 'Mon parcours' },
  { href: '#/lessons', icon: 'cap', label: 'Mes cours' },
  { href: '#/chat', icon: 'chat', label: 'Conversation IA' },
  { href: '#/grammar', icon: 'book', label: 'Grammaire' },
  { href: '#/vocab', icon: 'cards', label: 'Vocabulaire', badge: 'due' },
  { href: '#/reading', icon: 'doc', label: 'Lecture' },
  { href: '#/listening', icon: 'headphones', label: 'Écoute & oral' },
  { sep: true },
  { href: '#/stats', icon: 'chart', label: 'Statistiques' },
  { href: '#/settings', icon: 'settings', label: 'Paramètres' },
];

const ROUTES = [
  [/^\/?$/, 'dashboard'],
  [/^\/dashboard$/, 'dashboard'],
  [/^\/onboarding$/, 'onboarding'],
  [/^\/path$/, 'path'],
  [/^\/chat(?:\/(\d+))?$/, 'chat'],
  [/^\/grammar$/, 'grammar'],
  [/^\/grammar\/mistakes$/, 'grammar', { mistakes: true }],
  [/^\/grammar\/([a-z_]+)$/, 'grammar'],
  [/^\/vocab(?:\/(review|deck|irregular|add))?$/, 'vocab'],
  [/^\/vocab\/(discover|cat)\/([a-z_]+)$/, 'vocab'],
  [/^\/reading(?:\/([\w:]+))?$/, 'reading'],
  [/^\/listening(?:\/(dictation|pronunciation))?$/, 'listening'],
  [/^\/listening\/dialogue\/([\w:]+)$/, 'listening', { dialogue: true }],
  [/^\/lessons(?:\/(\d+))?$/, 'lessons'],
  [/^\/stats$/, 'stats'],
  [/^\/settings$/, 'settings'],
];

export const app = {
  state: null,
  async refresh() {
    this.state = await get('/state');
    applyTheme(this.state.settings.theme);
    setSpeechPrefs({ voice: this.state.settings.voice, accent: this.state.settings.accent, rate: this.state.settings.speech_rate });
    renderChrome();
    return this.state;
  },
  go(hash) { if (location.hash === hash) route(); else location.hash = hash; },
};
window.__app = app;

// ---------------------------------------------------------------- thème
const media = matchMedia('(prefers-color-scheme: dark)');
export function applyTheme(pref) {
  try { localStorage.setItem('theme', pref || 'auto'); } catch { /* */ }
  const t = !pref || pref === 'auto' ? (media.matches ? 'dark' : 'light') : pref;
  document.documentElement.setAttribute('data-theme', t);
  const btn = $('#theme-toggle');
  if (btn) btn.innerHTML = icon(t === 'dark' ? 'sun' : 'moon', 17).s;
}
media.addEventListener('change', () => applyTheme(app.state?.settings?.theme));

// ---------------------------------------------------------------- cadre
function renderChrome() {
  const s = app.state;
  const cur = location.hash.split('/').slice(0, 2).join('/') || '#/dashboard';
  mount($('#nav'), html`${NAV.map((n) => n.sep ? html`<div class="sep"></div>` : html`
    <a href="${n.href}" class="${cur === n.href || (cur === '#' && n.href === '#/dashboard') ? 'active' : ''}">
      ${icon(n.icon, 18)}<span>${n.label}</span>
      ${n.badge === 'due' && s && s.due_cards ? html`<span class="badge accent">${s.due_cards}</span>` : ''}
    </a>`)}`);
  if (s) {
    const st = s.streak;
    const pill = $('#streak-pill');
    pill.className = 'streak-pill' + (st.today_done ? ' on' : '');
    pill.innerHTML = icon('flame', 16).s + `<span>${st.current} j</span>`;
    pill.title = `Série actuelle : ${st.current} jour(s) — record : ${st.best}`;
  }
}

// ---------------------------------------------------------------- routeur
let cleanup = null;
let renderToken = 0;
async function route() {
  const path = location.hash.replace(/^#/, '') || '/';
  if (!app.state) {
    try { await app.refresh(); } catch (e) { mount($('#view'), errorBox(e)); return; }
  }
  if (!app.state.settings.onboarded && path !== '/onboarding' && path !== '/settings') {
    location.hash = '#/onboarding';
    return;
  }
  let match = null, name = 'dashboard', extra = {};
  for (const [rx, n, ex] of ROUTES) { const m = path.match(rx); if (m) { match = m; name = n; extra = ex || {}; break; } }
  if (!match) { location.hash = '#/dashboard'; return; }
  if (typeof cleanup === 'function') { try { cleanup(); } catch { /* */ } }
  cleanup = null;
  window.speechSynthesis && window.speechSynthesis.cancel();
  $('#sidebar').classList.remove('open');
  renderChrome();
  const token = ++renderToken;
  const view = $('#view');
  view.className = 'view' + (name === 'chat' ? ' wide' : '');
  view.style.padding = name === 'chat' ? '0' : '';
  view.style.maxWidth = name === 'chat' ? 'none' : '';
  view.innerHTML = '';
  void view.offsetWidth; // relance l'animation d'entrée
  try {
    const mod = await import(`./views/${name}.js`);
    if (token !== renderToken) return;
    const params = match.slice(1);
    cleanup = await mod.render(view, params, extra);
  } catch (e) {
    console.error(e);
    if (token === renderToken) mount(view, html`<div class="card">${errorBox(e)}</div>`);
  }
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', route);
export const refreshChrome = async () => { try { await app.refresh(); } catch { /* */ } };

// ---------------------------------------------------------------- suivi du temps d'étude réel
let lastActivity = Date.now();
let activeSeconds = 0;
['pointerdown', 'keydown', 'wheel', 'touchstart', 'user-activity'].forEach((ev) =>
  window.addEventListener(ev, () => { lastActivity = Date.now(); }, { passive: true }));
setInterval(() => {
  const speaking = window.speechSynthesis && window.speechSynthesis.speaking;
  if (document.visibilityState === 'visible' && (Date.now() - lastActivity < 90000 || speaking)) activeSeconds += 5;
}, 5000);
async function beat() {
  const sec = activeSeconds;
  activeSeconds = 0;
  try { await post('/heartbeat', { active_seconds: sec }); } catch { activeSeconds += sec; }
}
setInterval(beat, 20000);
window.addEventListener('pagehide', () => {
  if (activeSeconds) {
    fetch('/api/heartbeat', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'EnglishCoach' }, body: JSON.stringify({ active_seconds: activeSeconds }) }).catch(() => {});
  }
  navigator.sendBeacon && navigator.sendBeacon('/api/bye', '');
});

// ---------------------------------------------------------------- boutons globaux
$('#theme-toggle').addEventListener('click', async () => {
  const curT = document.documentElement.getAttribute('data-theme');
  const next = curT === 'dark' ? 'light' : 'dark';
  applyTheme(next);
  try { await post('/settings', { theme: next }); app.state.settings.theme = next; } catch { /* */ }
});
$('#menu-btn').innerHTML = icon('menu', 20).s;
$('#menu-btn').addEventListener('click', () => $('#sidebar').classList.toggle('open'));
document.addEventListener('click', (e) => {
  const sb = $('#sidebar');
  if (sb.classList.contains('open') && !sb.contains(e.target) && !e.target.closest('#menu-btn')) sb.classList.remove('open');
});

route();
checkUpdate().catch(() => {}); // sans Internet : aucun message, l'application reste utilisable
export { esc, raw };
