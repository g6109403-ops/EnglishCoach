// Grammaire : thèmes, fiches de cours, exercices intégrés et générés par Gemini, carnet d'erreurs.
import { get, post } from '../api.js';
import { app } from '../app.js';
import { $, $$, busy, errorBox, html, icon, levelBadge, levelOptions, loading, masteryBar, mount, pct, plural, promptHtml, timeAgo } from '../ui.js';
import { speak, ttsSupported } from '../speech.js';
import { runExercises } from './runner.js';

export async function render(el, params, extra) {
  if (extra.mistakes) return mistakesPage(el);
  if (params[0]) return topicPage(el, params[0]);
  return topicsPage(el);
}

async function topicsPage(el) {
  mount(el, loading());
  const [data, mk] = await Promise.all([get('/grammar/topics'), get('/mistakes')]);
  const nMist = mk.exercises.length;
  const inLevel = data.topics.filter((t) => t.in_level);
  const others = data.topics.filter((t) => !t.in_level);
  const card = (t) => html`<a class="card topic-card clickable" href="#/grammar/${t.id}" style="color:inherit;text-decoration:none">
    <div class="row between nowrap"><h3>${t.title}</h3>${levelBadge(t.level)}</div>
    <div class="muted" style="font-size:.88rem">${t.fr}</div>
    <div class="mastery">${masteryBar(t.mastery)}<span>${t.attempts ? pct(t.mastery) : 'Pas commencé'}</span></div>
    ${t.attempts >= 3 && t.mastery < 0.7 ? html`<div class="mt-s"><span class="badge warn">Point faible</span></div>` : ''}
  </a>`;
  mount(el, html`
    <div class="page-head"><div><h1>Grammaire et conjugaison</h1><p>Fiches de cours, exercices corrigés et exercices illimités générés par l'IA.</p></div>
      <a class="btn" href="#/grammar/mistakes">${icon('redo', 16)} Mon carnet d'erreurs ${nMist ? html`<span class="badge bad">${nMist}</span>` : ''}</a></div>
    <h2>Au programme du niveau ${data.level}</h2>
    <div class="auto-grid mb">${inLevel.map(card)}</div>
    <h2 class="mt">Tous les autres thèmes</h2>
    <div class="auto-grid">${others.map(card)}</div>`);
}

async function topicPage(el, tid) {
  mount(el, loading());
  const t = await get('/grammar/topic/' + tid);
  const r = t.rule;
  const fmts = app.state.formats;
  const defFmts = ['gap', 'mcq', 'correct', 'translate_fr_en', 'build', 'rephrase'];
  const aiOn = app.state.ai.configured;
  const level = app.state.settings.level || t.level;
  mount(el, html`
    <div class="crumbs"><a href="#/grammar">Grammaire</a> › ${t.title}</div>
    <div class="page-head"><div><h1>${t.title}</h1><p>${t.fr} · niveau ${t.level}</p></div>
      <div class="row">${t.attempts ? html`<span class="muted" style="font-size:.88rem">Maîtrise ${pct(t.mastery)} · ${plural(t.attempts, 'essai')}</span>` : ''}</div></div>
    <div class="grid" style="grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);align-items:start" id="tgrid">
      <div class="card pad-lg rule">
        <div class="summary">${r.summary}</div>
        <h3>Formation</h3><ul>${r.form.map((f) => html`<li>${f}</li>`)}</ul>
        <h3>Emplois</h3><ul>${r.uses.map((f) => html`<li>${f}</li>`)}</ul>
        ${r.markers && r.markers.length ? html`<h3>Mots repères</h3><div class="chips">${r.markers.map((m) => html`<span class="chip" style="cursor:default">${m}</span>`)}</div>` : ''}
        <h3>Pièges à éviter</h3><ul>${r.pitfalls.map((f) => html`<li>${f}</li>`)}</ul>
        <h3>Exemples</h3>
        ${r.examples.map((e) => html`<div class="example-row">${ttsSupported ? html`<button class="btn ghost icon sm" data-say="${e[0]}">${icon('volume', 15)}</button>` : ''}
          <div><div class="en">${e[0]}</div><div class="fr">${e[1]}</div></div></div>`)}
      </div>
      <div class="stack">
        <div class="card">
          <h3>${icon('book', 17)} Exercices corrigés</h3>
          <p class="muted" style="font-size:.9rem">${t.builtin} exercices intégrés, disponibles hors ligne. Ceux que vous avez ratés reviennent en priorité.</p>
          <button class="btn primary block" id="builtin">${icon('play', 16)} Commencer (8 questions)</button>
        </div>
        <div class="card">
          <h3>${icon('sparkle', 17)} Exercices générés par l'IA</h3>
          <p class="muted" style="font-size:.9rem">Des exercices toujours nouveaux, adaptés à votre niveau, avec correction intelligente des réponses libres.</p>
          <div class="label-sm">Formats</div>
          <div class="chips mt-s" id="fmts">${Object.entries(fmts).map(([k, v]) => html`<button class="chip ${defFmts.includes(k) ? 'on' : ''}" data-f="${k}">${v}</button>`)}</div>
          <div class="row mt nowrap">
            <div class="field" style="flex:1"><label>Nombre</label><select class="input" id="count"><option>5</option><option selected>8</option><option>10</option><option>12</option></select></div>
            <div class="field" style="flex:2"><label>Niveau</label><select class="input" id="lvl">${levelOptions(level)}</select></div>
          </div>
          <button class="btn primary block mt" id="gen" ${aiOn ? '' : 'disabled'}>${icon('wand', 16)} Générer</button>
          ${aiOn ? '' : html`<p class="faint mt-s" style="font-size:.82rem">Nécessite une clé Gemini — <a href="#/settings">configurer</a>.</p>`}
          <div id="gen-err" class="mt-s"></div>
        </div>
        ${t.mistakes.length ? html`<div class="card"><h3>${icon('redo', 17)} Erreurs récentes</h3>
          ${t.mistakes.map((m) => html`<div class="corr"><div style="font-size:.9rem">${promptHtml(m.prompt)}</div>
            <div class="fix" style="font-size:.9rem"><del>${m.user_answer || '(vide)'}</del> → <ins>${m.expected}</ins></div></div>`)}</div>` : ''}
      </div>
    </div>`);
  if (window.innerWidth < 900) $('#tgrid', el).style.gridTemplateColumns = '1fr';
  $$('[data-say]', el).forEach((b) => (b.onclick = () => speak(b.dataset.say)));
  $$('#fmts .chip', el).forEach((c) => (c.onclick = () => c.classList.toggle('on')));
  const back = () => topicPage(el, tid);
  const run = (items, title, more) => runExercises(el, items, {
    title, sessionKind: 'grammar', onExit: back,
    onRestart: (wrong) => run(wrong, title + ' — erreurs', more), onMore: more,
  });
  const startBuiltin = async () => { const d = await get(`/grammar/topic/${tid}/builtin?count=8`); run(d.items, t.title, startBuiltin); };
  $('#builtin', el).onclick = startBuiltin;
  const generate = async () => {
    const formats = $$('#fmts .chip.on', el).map((c) => c.dataset.f);
    const btn = $('#gen', el);
    try {
      const d = await busy(btn, () => post(`/grammar/topic/${tid}/generate`, { formats, count: +$('#count', el).value, level: $('#lvl', el).value }), 'Gemini prépare vos exercices…');
      run(d.items, t.title + ' (IA)', async () => {
        mount(el, loading('Gemini prépare une nouvelle série…'));
        try {
          const d2 = await post(`/grammar/topic/${tid}/generate`, { formats, count: d.items.length, level: $('#lvl') ? $('#lvl').value : level });
          run(d2.items, t.title + ' (IA)', null);
        } catch (e) { mount(el, html`<div class="card">${errorBox(e)}<button class="btn mt" id="bk">Retour</button></div>`); $('#bk', el).onclick = back; }
      });
    } catch (e) { mount($('#gen-err', el), errorBox(e)); }
  };
  $('#gen', el).onclick = generate;
}

async function mistakesPage(el) {
  mount(el, loading());
  const d = await get('/mistakes');
  let tab = 'ex';
  const draw = () => {
    mount(el, html`
      <div class="crumbs"><a href="#/grammar">Grammaire</a> › Carnet d'erreurs</div>
      <div class="page-head"><div><h1>Mon carnet d'erreurs</h1><p>Chaque erreur reste ici jusqu'à ce que vous la corrigiez dans un exercice.</p></div>
        ${d.exercises.length ? html`<button class="btn primary" id="practice">${icon('redo', 16)} Corriger mes erreurs (${Math.min(10, d.exercises.length)})</button>` : ''}</div>
      <div class="seg mb"><button class="${tab === 'ex' ? 'on' : ''}" data-t="ex">Exercices (${d.exercises.length})</button>
        <button class="${tab === 'conv' ? 'on' : ''}" data-t="conv">Conversations (${d.conversation.length})</button></div>
      <div class="card">
      ${tab === 'ex' ? (d.exercises.length ? d.exercises.map((m) => html`<div class="corr">
          <div class="row between"><span class="badge">${m.topic_title}</span><span class="faint" style="font-size:.8rem">${timeAgo(m.ts)}</span></div>
          <div class="mt-s">${promptHtml(m.prompt)}</div>
          <div class="fix"><del>${m.user_answer || '(sans réponse)'}</del> → <ins>${m.expected}</ins></div></div>`)
        : html`<div class="empty"><div class="ico-big">${icon('check', 26)}</div>Aucune erreur en attente. Bravo !</div>`)
      : (d.conversation.length ? d.conversation.map((c) => html`<div class="corr">
          <div class="row between"><span class="badge">${c.session}</span><span class="faint" style="font-size:.8rem">${timeAgo(c.ts)}</span></div>
          <div class="fix mt-s"><del>${c.original}</del> → <ins>${c.corrected}</ins></div>
          <div class="why">${c.explanation_fr}</div></div>`)
        : html`<div class="empty"><div class="ico-big">${icon('chat', 26)}</div>Les erreurs relevées pendant vos conversations apparaîtront ici.</div>`)}
      </div>`);
    $$('[data-t]', el).forEach((b) => (b.onclick = () => { tab = b.dataset.t; draw(); }));
    const p = $('#practice', el);
    if (p) p.onclick = async () => {
      const items = (await get('/mistakes/practice?count=10')).items;
      runExercises(el, items, { title: 'Correction de mes erreurs', sessionKind: 'mistakes', onExit: () => mistakesPage(el),
        onRestart: (w) => runExercises(el, w, { title: 'Correction de mes erreurs', sessionKind: 'mistakes', onExit: () => mistakesPage(el) }) });
    };
  };
  draw();
}
