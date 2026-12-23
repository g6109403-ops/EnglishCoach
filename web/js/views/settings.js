// Paramètres : profil, objectifs, thème, clé Gemini, voix, sauvegarde des données.
import { get, post } from '../api.js';
import { app, applyTheme, refreshChrome } from '../app.js';
import { $, busy, confirmDialog, errorBox, html, icon, levelOptions, mount, raw, toast } from '../ui.js';
import { checkUpdate, installUpdate } from '../update.js';
import { englishVoices, setSpeechPrefs, speak, sttSupported, ttsSupported, voicesReady, listen } from '../speech.js';

export async function render(el) {
  await app.refresh();
  await voicesReady;
  const s = app.state.settings;
  const ai = app.state.ai;
  const voices = englishVoices();
  mount(el, html`
    <div class="page-head"><div><h1>Paramètres</h1><p>Vos données restent sur ce PC. Version ${app.state.version}.</p></div></div>
    <div class="grid g2" style="align-items:start">
      <div class="stack">
        <div class="card"><h2>${icon('key', 18)} Intelligence artificielle (Google Gemini)</h2>
          <div class="alert ${ai.configured ? (ai.last_error ? 'warn' : 'good') : 'info'} mb"><span class="ico">${icon(ai.configured ? 'check' : 'info', 18)}</span><div>
            ${ai.configured ? html`<div class="title">Clé configurée ${ai.source === 'env' ? '(variable d\'environnement GEMINI_API_KEY)' : ''}</div><p>Clé : <code>${ai.masked}</code> · modèle : <code>${ai.model}</code></p>
              ${ai.last_model && ai.last_model !== ai.model ? html`<p>Le modèle choisi étant saturé, la dernière réponse a été fournie par <code>${ai.last_model}</code> (bascule automatique).</p>` : ''}
              ${ai.last_error ? html`<p>Dernière erreur : ${ai.last_error.message}</p>` : ''}`
              : html`<div class="title">Aucune clé configurée</div><p>Les fonctions IA (conversation, exercices générés, correction des réponses libres) sont désactivées. Le reste de l'application fonctionne normalement.</p>`}</div></div>
          <div class="field"><label>Clé API Gemini</label>
            <div class="row nowrap"><input class="input" id="key" type="password" autocomplete="off" placeholder="${ai.configured ? 'Saisir une nouvelle clé pour la remplacer' : 'Collez votre clé API ici'}">
            <button class="btn primary" id="savekey">Enregistrer</button></div>
            <div class="hint">Obtenez une clé gratuite sur <b>aistudio.google.com/apikey</b> (compte Google requis). La clé est chiffrée avec la protection Windows (DPAPI) dans le dossier de données de l'application : elle n'est jamais envoyée au navigateur ni écrite dans le dossier du projet.</div></div>
          <div id="keyres" class="mt-s"></div>
          ${ai.configured ? html`<div class="row mt">
            <button class="btn" id="test">${icon('zap', 15)} Tester la connexion</button>
            ${ai.source !== 'env' ? html`<button class="btn danger" id="rmkey">${icon('trash', 15)} Supprimer la clé</button>` : ''}</div>
            <div class="field mt"><label>Modèle</label><div class="row nowrap"><select class="input" id="model"><option>${ai.model}</option></select><button class="btn" id="loadmodels" title="Actualiser la liste">${icon('refresh', 15)}</button></div>
            <div class="hint">« gemini-flash-latest » suit automatiquement le dernier modèle Flash : rapide, économique et adapté à l'usage pédagogique. Si le modèle choisi est saturé ou hors quota, l'application bascule automatiquement sur un autre modèle Flash.</div></div>` : ''}
          <details class="mt"><summary style="cursor:pointer;font-weight:600">Limites à connaître</summary><ul class="muted" style="font-size:.88rem">
            <li>L'offre gratuite de Gemini limite le nombre de requêtes par minute et par jour : en cas de dépassement, l'application l'indique et il suffit d'attendre.</li>
            <li>Avec l'offre gratuite, Google peut utiliser les échanges pour améliorer ses services : n'y écrivez pas d'informations personnelles sensibles.</li>
            <li>L'IA peut se tromper ponctuellement : en cas de doute sur une correction, vérifiez avec la fiche de grammaire.</li>
            <li>Une connexion Internet est nécessaire pour les fonctions IA et les voix « Natural » d'Edge.</li></ul></details>
        </div>
        <div class="card"><h2>${icon('download', 18)} Sauvegarde des données</h2>
          <p class="muted" style="font-size:.9rem">Progression, cartes, conversations et réglages sont enregistrés automatiquement (base SQLite locale, sauvegarde quotidienne automatique des 7 derniers jours).</p>
          <div class="row"><button class="btn" id="export">${icon('download', 15)} Exporter mes données</button>
            <label class="btn">${icon('upload', 15)} Importer une sauvegarde<input type="file" id="import" accept=".json,application/json" hidden></label></div>
          <div class="row mt"><button class="btn danger" id="reset">${icon('trash', 15)} Tout réinitialiser…</button></div>
        </div>
      </div>
      <div class="stack">
        <div class="card"><h2>${icon('user', 18)} Profil et objectifs</h2>
          <div class="stack" style="gap:12px">
            <div class="field"><label>Prénom (facultatif)</label><input class="input" id="name" value="${s.name || ''}"></div>
            <div class="field"><label>Niveau de travail</label><select class="input" id="level">${levelOptions(s.level || 'B1')}</select>
              <div class="hint">Détermine la difficulté des contenus générés et votre parcours.</div></div>
            <div class="grid g2">
              <div class="field"><label>Minutes par jour</label><select class="input" id="daily">${[5, 10, 15, 20, 30, 45, 60].map((m) => html`<option ${m === s.daily_minutes ? raw('selected') : ''}>${m}</option>`)}</select></div>
              <div class="field"><label>Jours par semaine</label><select class="input" id="weekly">${[2, 3, 4, 5, 6, 7].map((m) => html`<option ${m === s.weekly_days ? raw('selected') : ''}>${m}</option>`)}</select></div>
            </div>
            <div class="field"><label>Nouveaux mots proposés par jour</label><select class="input" id="nw">${[5, 10, 15, 20].map((m) => html`<option ${m === s.new_words_per_day ? raw('selected') : ''}>${m}</option>`)}</select></div>
            <button class="btn primary" id="saveprof">Enregistrer</button>
          </div></div>
        <div class="card"><h2>${icon('sun', 18)} Apparence</h2>
          <div class="seg" id="theme">${[['auto', 'Automatique'], ['light', 'Clair'], ['dark', 'Sombre']].map(([k, l]) => html`<button data-t="${k}" class="${(s.theme || 'auto') === k ? 'on' : ''}">${l}</button>`)}</div></div>
        <div class="card"><h2>${icon('volume', 18)} Voix et micro</h2>
          ${ttsSupported ? html`<div class="field"><label>Voix anglaise</label><select class="input" id="voice"><option value="">Automatique (meilleure voix disponible)</option>
              ${voices.map((v) => html`<option value="${v.name}" ${v.name === s.voice ? raw('selected') : ''}>${v.name} (${v.lang})</option>`)}</select>
              <div class="hint">${voices.some((v) => /natural/i.test(v.name)) ? 'Les voix « Natural » sont les plus réalistes.' : 'Astuce : Microsoft Edge propose des voix « Natural » très réalistes.'}</div></div>
            <div class="field mt"><label>Accent préféré</label><div class="seg" id="accent">${[['en-US', 'Américain'], ['en-GB', 'Britannique']].map(([k, l]) => html`<button data-a="${k}" class="${s.accent === k ? 'on' : ''}">${l}</button>`)}</div></div>
            <div class="field mt"><label>Vitesse : <span id="ratev">${s.speech_rate}</span></label><input type="range" id="rate" min="0.6" max="1.2" step="0.05" value="${s.speech_rate}"></div>
            <button class="btn mt" id="testvoice">${icon('play', 15)} Tester la voix</button>`
            : html`<p class="muted">Synthèse vocale indisponible dans ce navigateur.</p>`}
          <div class="mt">${sttSupported ? html`<button class="btn" id="testmic">${icon('mic', 15)} Tester le micro</button> <span id="micres" class="muted"></span>`
            : html`<p class="muted" style="font-size:.88rem">Reconnaissance vocale indisponible dans ce navigateur (utilisez Edge ou Chrome).</p>`}</div>
        </div>
        <div class="card"><h2>${icon('info', 18)} À propos</h2>
          <p class="muted" style="font-size:.9rem">English Coach ${app.state.version} — application locale légère (Python + navigateur, sans dépendance). Les mises à jour sont proposées au démarrage ; vos données, stockées séparément, sont conservées.</p>
          <button class="btn" id="chkupd">${icon('refresh', 15)} Rechercher une mise à jour</button></div>
      </div>
    </div>`);

  // ---- mise à jour
  $('#chkupd', el).onclick = async (e) => {
    try {
      const u = await busy(e.currentTarget, () => checkUpdate(true), 'Recherche…');
      if (u.error) toast(u.error, 'bad', 5000);
      else if (!u.available) toast('Vous avez la dernière version', 'good');
      else if (!u.installable) toast(`Version ${u.latest} disponible : utilisez « git pull ».`);
      else await installUpdate(u);
    } catch (err) { toast(err.message, 'bad'); }
  };

  // ---- clé API
  $('#savekey', el).onclick = async (e) => {
    const key = $('#key', el).value.trim();
    if (!key) return toast('Collez votre clé API dans le champ.');
    try {
      const r = await busy(e.currentTarget, () => post('/ai/key', { key }), 'Vérification…');
      if (r.ok) { toast('Clé enregistrée et vérifiée', 'good'); await render(el); }
      else mount($('#keyres', el), errorBox({ ...r.error, isAI: true, message: r.error.message + " La clé a été enregistrée ; vérifiez-la ou réessayez plus tard." }));
    } catch (err) { mount($('#keyres', el), errorBox(err)); }
  };
  $('#key', el).addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#savekey', el).click(); });
  const test = $('#test', el);
  if (test) test.onclick = async () => {
    try {
      const r = await busy(test, () => post('/ai/test'), 'Test…');
      mount($('#keyres', el), html`<div class="alert good"><span class="ico">${icon('check', 18)}</span><div>Gemini répond (${r.model}, ${r.latency_ms} ms).</div></div>`);
    } catch (err) { mount($('#keyres', el), errorBox(err)); }
  };
  const rm = $('#rmkey', el);
  if (rm) rm.onclick = async () => {
    if (!(await confirmDialog('Supprimer la clé API ?', 'Les fonctions IA seront désactivées jusqu\'à ce que vous en ajoutiez une nouvelle.', { okLabel: 'Supprimer', danger: true }))) return;
    await post('/ai/key', { key: '' });
    toast('Clé supprimée');
    render(el);
  };
  const lm = $('#loadmodels', el);
  const loadModels = async (refresh) => {
    try {
      const r = await get('/ai/models' + (refresh ? '?refresh=1' : ''));
      const sel = $('#model', el);
      const names = r.models.map((m) => m.name);
      if (!names.includes(r.current)) names.unshift(r.current);
      mount(sel, html`${names.map((n) => html`<option ${n === r.current ? raw('selected') : ''}>${n}</option>`)}`);
    } catch (err) { if (refresh) mount($('#keyres', el), errorBox(err)); }
  };
  if (lm) {
    lm.onclick = () => busy(lm, () => loadModels(true));
    loadModels(false);
    $('#model', el).onchange = async (e) => { await post('/ai/model', { model: e.target.value }); toast('Modèle : ' + e.target.value, 'good'); refreshChrome(); };
  }

  // ---- profil
  $('#saveprof', el).onclick = async () => {
    await post('/settings', { name: $('#name', el).value.trim(), level: $('#level', el).value, daily_minutes: +$('#daily', el).value, weekly_days: +$('#weekly', el).value, new_words_per_day: +$('#nw', el).value });
    toast('Profil enregistré', 'good');
    refreshChrome();
  };
  el.querySelectorAll('#theme [data-t]').forEach((b) => (b.onclick = async () => {
    await post('/settings', { theme: b.dataset.t });
    app.state.settings.theme = b.dataset.t;
    applyTheme(b.dataset.t);
    el.querySelectorAll('#theme [data-t]').forEach((x) => x.classList.toggle('on', x === b));
  }));

  // ---- voix
  if (ttsSupported) {
    const saveVoice = async (patch) => {
      await post('/settings', patch);
      Object.assign(app.state.settings, patch);
      const st = app.state.settings;
      setSpeechPrefs({ voice: st.voice, accent: st.accent, rate: st.speech_rate });
    };
    $('#voice', el).onchange = (e) => saveVoice({ voice: e.target.value });
    el.querySelectorAll('#accent [data-a]').forEach((b) => (b.onclick = async () => {
      await saveVoice({ accent: b.dataset.a });
      el.querySelectorAll('#accent [data-a]').forEach((x) => x.classList.toggle('on', x === b));
    }));
    $('#rate', el).oninput = (e) => { $('#ratev', el).textContent = e.target.value; };
    $('#rate', el).onchange = (e) => saveVoice({ speech_rate: +e.target.value });
    $('#testvoice', el).onclick = () => speak('Hello! This is how I sound. Practice makes perfect.', { rate: +$('#rate', el).value, voiceName: $('#voice', el).value || undefined });
  }
  const tm = $('#testmic', el);
  if (tm) tm.onclick = async () => {
    tm.classList.add('recording');
    $('#micres', el).textContent = 'Dites quelque chose en anglais…';
    try {
      const r = await listen({ onInterim: (t) => { $('#micres', el).textContent = t; } }).promise;
      $('#micres', el).textContent = r.transcript ? '✓ « ' + r.transcript + ' »' : 'Rien entendu.';
    } catch (err) { $('#micres', el).textContent = err.message; }
    tm.classList.remove('recording');
  };

  // ---- données
  $('#export', el).onclick = async () => {
    const data = await get('/data/export');
    const blob = new Blob([JSON.stringify(data, null, 1)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `english-coach-sauvegarde-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    toast('Sauvegarde téléchargée', 'good');
  };
  $('#import', el).onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    if (!(await confirmDialog('Importer cette sauvegarde ?', 'Les données actuelles seront remplacées (une copie de sécurité est faite automatiquement avant l\'import).', { okLabel: 'Importer' }))) return;
    try {
      const payload = JSON.parse(await f.text());
      await post('/data/import', payload);
      toast('Données importées', 'good');
      await refreshChrome();
      location.hash = '#/dashboard';
    } catch (err) { toast(err.message || 'Fichier invalide', 'bad', 5000); }
  };
  $('#reset', el).onclick = async () => {
    if (!(await confirmDialog('Tout réinitialiser ?', 'Progression, cartes, conversations et réglages seront effacés (une copie de sécurité de la base est conservée dans le dossier de sauvegardes). La clé API est conservée.', { okLabel: 'Tout effacer', danger: true }))) return;
    await post('/data/reset', { confirm: 'RESET' });
    toast('Données réinitialisées');
    await refreshChrome();
    location.hash = '#/onboarding';
  };
}
