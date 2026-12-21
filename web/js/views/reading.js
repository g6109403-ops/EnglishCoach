// Compréhension écrite : textes intégrés et générés, glossaire interactif, questions corrigées.
import { get, post } from '../api.js';
import { app, refreshChrome } from '../app.js';
import { $, $$, busy, errorBox, esc, html, icon, levelBadge, levelOptions, loading, mount, pct, raw, toast } from '../ui.js';
import { speak, stopSpeaking, ttsSupported } from '../speech.js';

const TYPE_LABELS = { article: 'Article', story: 'Histoire courte', dialogue: 'Dialogue', science: 'Texte scientifique', news: 'Actualité fictive', documentary: 'Documentaire', email: 'E-mail / lettre' };

export async function render(el, params) {
  if (params[0]) return textPage(el, params[0]);
  return listPage(el);
}

async function listPage(el) {
  mount(el, loading());
  const d = await get('/reading');
  const aiOn = app.state.ai.configured;
  let filter = localStorage.getItem('reading-filter') || 'all';
  const draw = () => {
    const texts = d.texts.filter((t) => filter === 'all' || t.level === filter);
    mount(el, html`
      <div class="page-head"><div><h1>Compréhension écrite</h1><p>Lisez, cliquez sur les mots soulignés pour leur sens, puis répondez aux questions.</p></div></div>
      <div class="card mb">
        <h3>${icon('sparkle', 17)} Générer un texte adapté à votre niveau</h3>
        <div class="grid g4" style="align-items:end">
          <div class="field"><label>Niveau</label><select class="input" id="lvl">${levelOptions(app.state.settings.level || 'B1')}</select></div>
          <div class="field"><label>Type de texte</label><select class="input" id="type">${Object.entries(TYPE_LABELS).map(([k, v]) => html`<option value="${k}">${v}</option>`)}</select></div>
          <div class="field"><label>Sujet (facultatif)</label><input class="input" id="topic" placeholder="ex. l'espace, le football…"></div>
          <button class="btn primary" id="gen" ${aiOn ? '' : 'disabled'}>${icon('wand', 16)} Générer</button>
        </div>
        ${aiOn ? '' : html`<p class="faint mt-s" style="font-size:.84rem">La génération nécessite une clé Gemini (<a href="#/settings">Paramètres</a>). Les textes intégrés ci-dessous restent disponibles.</p>`}
        <div id="err" class="mt-s"></div>
      </div>
      <div class="row between mb"><h2 style="margin:0">Bibliothèque</h2>
        <div class="seg">${['all', 'A1', 'A2', 'B1', 'B2', 'C1', 'C2'].map((l) => html`<button class="${filter === l ? 'on' : ''}" data-f="${l}">${l === 'all' ? 'Tous' : l}</button>`)}</div></div>
      <div class="auto-grid">${texts.map((t) => html`<a class="card clickable" style="color:inherit;text-decoration:none" href="#/reading/${t.id}">
        <div class="row between nowrap">${levelBadge(t.level)}<span class="row nowrap" style="gap:6px">${t.source === 'ai' ? html`<span class="badge">${icon('sparkle', 11)} IA</span>` : ''}
          ${t.score != null ? html`<span class="badge ${t.score >= 0.7 ? 'good' : 'warn'}">${pct(t.score)}</span>` : ''}</span></div>
        <h3 class="mt-s" style="margin-bottom:4px">${t.title}</h3>
        <div class="faint" style="font-size:.84rem">${TYPE_LABELS[t.type] || t.type} · ${t.words} mots</div></a>`)}</div>
      ${texts.length ? '' : html`<div class="card empty">Aucun texte pour ce niveau. Générez-en un avec l'IA !</div>`}`);
    $$('[data-f]', el).forEach((b) => (b.onclick = () => { filter = b.dataset.f; localStorage.setItem('reading-filter', filter); draw(); }));
    $('#gen', el).onclick = async (e) => {
      try {
        const t = await busy(e.currentTarget, () => post('/reading/generate', { level: $('#lvl', el).value, type: $('#type', el).value, topic: $('#topic', el).value }), 'Gemini écrit votre texte…');
        location.hash = '#/reading/' + t.id;
      } catch (err) { mount($('#err', el), errorBox(err)); }
    };
  };
  draw();
}

/** Découpe le texte et entoure les mots du glossaire (échappement sûr). */
export function glossed(text, glossary) {
  const words = (glossary || []).map((g, i) => ({ w: g.word, i })).filter((g) => g.w && g.w.length > 1).sort((a, b) => b.w.length - a.w.length);
  const paras = String(text || '').split(/\n\s*\n/);
  if (!words.length) return raw(paras.map((p) => `<p>${esc(p).replace(/\n/g, '<br>')}</p>`).join(''));
  const rx = new RegExp('(?<![\\w])(' + words.map((g) => g.w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')(?![\\w])', 'gi');
  const used = new Set();
  const out = paras.map((p) => {
    const parts = p.split(rx);
    return '<p>' + parts.map((part, k) => {
      if (k % 2 === 1) {
        const g = words.find((x) => x.w.toLowerCase() === part.toLowerCase());
        if (g && !used.has(g.i)) { used.add(g.i); return `<mark class="gloss" data-g="${g.i}" tabindex="0">${esc(part)}</mark>`; }
      }
      return esc(part).replace(/\n/g, '<br>');
    }).join('') + '</p>';
  });
  return raw(out.join(''));
}

export function bindGlossary(root, glossary) {
  let pop = null;
  const close = () => { if (pop) { pop.remove(); pop = null; } $$('mark.gloss.on', root).forEach((m) => m.classList.remove('on')); };
  $$('mark.gloss', root).forEach((m) => {
    const open = (e) => {
      e.stopPropagation();
      close();
      const g = glossary[+m.dataset.g];
      m.classList.add('on');
      pop = document.createElement('div');
      pop.className = 'popover';
      pop.innerHTML = html`<b>${g.word}</b> ${ttsSupported ? html`<button class="btn ghost icon sm" data-s>${icon('volume', 14)}</button>` : ''}<div style="color:var(--accent-text);font-weight:600">${g.meaning_fr}</div>
        ${g.note ? html`<div class="faint" style="font-size:.82rem">${g.note}</div>` : ''}<button class="btn sm mt-s" data-a>${icon('plus', 14)} Ajouter à mes cartes</button>`.s;
      document.body.appendChild(pop);
      const r = m.getBoundingClientRect();
      pop.style.left = Math.min(window.innerWidth - 320, r.left + window.scrollX) + 'px';
      pop.style.top = r.bottom + window.scrollY + 6 + 'px';
      const s = pop.querySelector('[data-s]');
      if (s) s.onclick = (ev) => { ev.stopPropagation(); speak(g.word); };
      pop.querySelector('[data-a]').onclick = async (ev) => {
        ev.stopPropagation();
        try {
          const res = await post('/vocab/cards', { word: g.word, translation: g.meaning_fr, example: '', category: 'custom', source: 'reading' });
          toast(res.existing ? 'Déjà dans vos cartes' : `« ${g.word} » ajouté à vos cartes`, 'good');
          refreshChrome();
          close();
        } catch (err) { toast(err.message, 'bad'); }
      };
      pop.addEventListener('click', (ev) => ev.stopPropagation());
    };
    m.addEventListener('click', open);
    m.addEventListener('keydown', (e) => { if (e.key === 'Enter') open(e); });
  });
  document.addEventListener('click', close);
  return () => { close(); document.removeEventListener('click', close); };
}

/** Formulaire de questions + correction (partagé avec les dialogues d'écoute). */
export function questionsForm(root, data, submitUrl, onDone) {
  const qs = data.questions;
  mount(root, html`<form id="qform">${qs.map((q, n) => html`<div class="q-block" data-q="${q.index}">
      <div class="q-title"><span class="q-num">${n + 1}</span><span>${q.question} ${q.skill === 'vocabulary' ? html`<span class="badge">vocabulaire</span>` : ''}</span></div>
      ${q.type === 'open' ? html`<textarea class="input" name="q${q.index}" rows="2" placeholder="Répondez en anglais…"></textarea>`
        : html`<div class="chips">${q.options.map((o) => html`<label class="chip"><input type="radio" name="q${q.index}" value="${o}" style="display:none">${o}</label>`)}</div>`}
      <div class="q-res"></div></div>`)}
    <div class="row mt"><button class="btn primary lg" type="submit">${icon('check', 18)} Corriger</button><span class="faint" style="font-size:.85rem" id="qhint"></span></div></form>`);
  const form = $('#qform', root);
  $$('label.chip', form).forEach((l) => l.addEventListener('click', () => {
    $$(`input[name="${l.querySelector('input').name}"]`, form).forEach((i) => i.parentElement.classList.remove('on'));
    l.classList.add('on');
  }));
  form.onsubmit = async (e) => {
    e.preventDefault();
    const answers = {};
    qs.forEach((q) => {
      const v = q.type === 'open' ? form.querySelector(`[name="q${q.index}"]`).value : (form.querySelector(`[name="q${q.index}"]:checked`) || {}).value;
      answers[q.index] = v || '';
    });
    const missing = qs.filter((q) => !answers[q.index]).length;
    if (missing && !form.dataset.warned) { form.dataset.warned = '1'; mount($('#qhint', form), html`${missing} question(s) sans réponse — cliquez à nouveau sur Corriger pour valider quand même.`); return; }
    const btn = form.querySelector('button[type=submit]');
    let res;
    try { res = await busy(btn, () => post(submitUrl, { answers }), 'Correction…'); } catch (err) { mount($('#qhint', form), errorBox(err)); return; }
    res.results.forEach((r) => {
      const blk = form.querySelector(`[data-q="${r.index}"]`);
      const cls = r.correct ? 'ok' : r.method === 'uncertain' ? 'unsure' : 'ko';
      mount(blk.querySelector('.q-res'), html`<div class="q-result ${cls}">
        <b>${r.correct ? '✓ Correct' : r.method === 'uncertain' ? '? À comparer avec la réponse modèle' : '✗ Incorrect'}</b>
        ${!r.correct || r.type === 'open' ? html` — réponse : <b>${r.answer}</b>` : ''}
        ${r.feedback_fr ? html`<div>${r.feedback_fr}</div>` : ''}
        ${r.explanation_fr ? html`<div class="muted" style="font-size:.86rem">${r.explanation_fr}</div>` : ''}</div>`);
      $$('input, textarea', blk).forEach((i) => (i.disabled = true));
      $$('label.chip', blk).forEach((l) => {
        const v = l.querySelector('input').value;
        if (v === r.answer) l.style.borderColor = 'var(--good)';
      });
    });
    btn.remove();
    mount($('#qhint', form), html`<span class="badge ${res.score >= 0.7 ? 'good' : 'warn'}" style="font-size:.95rem;padding:4px 12px">Score : ${pct(res.score)}</span>
      ${res.ai_error ? html` <span class="faint">Réponses libres non corrigées par l'IA : ${res.ai_error.message}</span>` : ''}`);
    refreshChrome();
    onDone && onDone(res);
  };
}

async function textPage(el, id) {
  mount(el, loading());
  const t = await get('/reading/' + id);
  mount(el, html`
    <div class="crumbs"><a href="#/reading">Lecture</a> › ${t.title}</div>
    <div class="page-head"><div><h1>${t.title}</h1><p>${levelBadge(t.level)} ${TYPE_LABELS[t.type] || t.type || ''} ${t.source === 'ai' ? '· généré par IA' : ''}</p></div>
      ${ttsSupported ? html`<div class="row"><button class="btn" id="read">${icon('volume', 16)} Écouter le texte</button><button class="btn ghost" id="stop" hidden>${icon('stop', 16)} Arrêter</button></div>` : ''}</div>
    <div class="card pad-lg reader" id="reader">${glossed(t.text, t.glossary)}</div>
    ${t.glossary.length ? html`<p class="faint mt-s" style="font-size:.84rem">${icon('info', 13)} Les mots soulignés en pointillés ont une explication : cliquez dessus.</p>` : ''}
    <div class="card pad-lg mt"><h2>Questions</h2><div id="qs"></div><div id="summary"></div></div>`);
  const unbind = bindGlossary(el, t.glossary);
  questionsForm($('#qs', el), t, `/reading/${id}/submit`, (res) => {
    if (res.summary_fr) mount($('#summary', el), html`<div class="alert info mt"><span class="ico">${icon('info', 18)}</span><div><div class="title">Résumé du texte</div><p>${res.summary_fr}</p></div></div>`);
  });
  const read = $('#read', el);
  if (read) {
    let stop = false;
    read.onclick = async () => {
      stop = false;
      read.hidden = true; $('#stop', el).hidden = false;
      for (const p of t.text.split(/\n\s*\n/)) { if (stop || !el.isConnected) break; await speak(p); }
      read.hidden = false; $('#stop', el).hidden = true;
    };
    $('#stop', el).onclick = () => { stop = true; stopSpeaking(); };
  }
  return () => { unbind(); stopSpeaking(); };
}
