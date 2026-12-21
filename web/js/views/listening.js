// Écoute et oral : dictées, prononciation (reconnaissance vocale), dialogues avec questions.
import { get, post } from '../api.js';
import { app, refreshChrome } from '../app.js';
import { $, $$, busy, errorBox, html, icon, levelBadge, levelOptions, loading, mount, pct, raw } from '../ui.js';
import { listen, speak, stopSpeaking, sttSupported, ttsSupported, voicesReady } from '../speech.js';
import { questionsForm } from './reading.js';

export async function render(el, params, extra) {
  if (extra.dialogue) return dialoguePage(el, params[0]);
  if (params[0] === 'dictation') return dictation(el);
  if (params[0] === 'pronunciation') return pronunciation(el);
  return home(el);
}

function supportNotes() {
  return html`${!ttsSupported ? html`<div class="alert warn mb"><span class="ico">${icon('alert', 18)}</span><div>La synthèse vocale n'est pas disponible dans ce navigateur : utilisez Microsoft Edge (voix naturelles) pour les exercices d'écoute.</div></div>` : ''}
    ${!sttSupported ? html`<div class="alert warn mb"><span class="ico">${icon('alert', 18)}</span><div>La reconnaissance vocale n'est pas disponible dans ce navigateur. Les exercices de prononciation nécessitent Edge ou Chrome.</div></div>` : ''}`;
}

async function home(el) {
  mount(el, loading());
  const d = await get('/listening');
  const aiOn = app.state.ai.configured;
  mount(el, html`
    <div class="page-head"><div><h1>Écoute et oral</h1><p>Entraînez votre oreille et votre prononciation avec les voix naturelles de votre navigateur.</p></div></div>
    ${supportNotes()}
    <div class="grid g2 mb">
      <a class="card clickable" style="color:inherit;text-decoration:none" href="#/listening/dictation">
        <div class="row nowrap"><div class="ico-tile">${icon('headphones', 19)}</div><div><h3 style="margin:0">Dictée</h3>
        <div class="muted" style="font-size:.9rem">Écoutez une phrase, écrivez-la : chaque mot est vérifié.</div></div></div></a>
      <a class="card clickable" style="color:inherit;text-decoration:none" href="#/listening/pronunciation">
        <div class="row nowrap"><div class="ico-tile">${icon('mic', 19)}</div><div><h3 style="margin:0">Prononciation</h3>
        <div class="muted" style="font-size:.9rem">Lisez une phrase à voix haute : la reconnaissance vocale vérifie ce qui est compris.</div></div></div></a>
    </div>
    <div class="card">
      <div class="card-head"><h2>Dialogues avec questions</h2></div>
      <div class="auto-grid">${d.dialogues.map((g) => html`<a class="card clickable" style="color:inherit;text-decoration:none;box-shadow:none" href="#/listening/dialogue/${g.id}">
        <div class="row between nowrap">${levelBadge(g.level)}${g.score != null ? html`<span class="badge ${g.score >= 0.7 ? 'good' : 'warn'}">${pct(g.score)}</span>` : g.source === 'ai' ? html`<span class="badge">${icon('sparkle', 11)} IA</span>` : ''}</div>
        <b class="mt-s" style="display:block">${g.title}</b></a>`)}</div>
      <div class="row mt" style="align-items:end">
        <div class="field"><label>Niveau</label><select class="input" id="lvl">${levelOptions(d.level)}</select></div>
        <div class="field" style="flex:1;min-width:200px"><label>Situation (facultatif)</label><input class="input" id="sit" placeholder="ex. à la banque, un entretien d'embauche…"></div>
        <button class="btn primary" id="gen" ${aiOn ? '' : 'disabled'}>${icon('wand', 16)} Générer un dialogue</button>
      </div>
      ${aiOn ? '' : html`<p class="faint mt-s" style="font-size:.84rem">La génération de dialogues nécessite une clé Gemini.</p>`}
      <div id="err" class="mt-s"></div>
    </div>`);
  $('#gen', el).onclick = async (e) => {
    try {
      const g = await busy(e.currentTarget, () => post('/listening/dialogue/generate', { level: $('#lvl', el).value, situation: $('#sit', el).value }), 'Gemini écrit le dialogue…');
      location.hash = '#/listening/dialogue/' + g.id;
    } catch (err) { mount($('#err', el), errorBox(err)); }
  };
}

function diffHtml(marks) {
  return html`<div class="diff">${marks.map((m) => html`<span class="w ${m.ok ? 'ok' : 'ko'}">${m.word}</span> `)}</div>`;
}

// ---------------------------------------------------------------- dictée
async function dictation(el) {
  const level = app.state.settings.level || 'B1';
  const aiOn = app.state.ai.configured;
  const start = async (src, lvl) => {
    mount(el, loading(src === 'ai' ? 'Gemini prépare des phrases…' : 'Chargement…'));
    let data;
    try {
      data = src === 'ai' ? await post('/listening/ai-sentences', { level: lvl, purpose: 'dictation', count: 6 })
        : await get(`/listening/dictation?level=${lvl}&count=6`);
    } catch (e) { mount(el, html`<div class="card">${errorBox(e)}<a class="btn mt" href="#/listening">Retour</a></div>`); return; }
    run(data.sentences, data.level || lvl);
  };
  const setup = () => {
    mount(el, html`<div class="crumbs"><a href="#/listening">Écoute</a> › Dictée</div>
      <div class="page-head"><div><h1>Dictée</h1><p>Écoutez autant de fois que nécessaire (vitesse normale ou lente), puis écrivez la phrase.</p></div></div>
      ${supportNotes()}
      <div class="card" style="max-width:560px"><div class="field"><label>Niveau</label><select class="input" id="lvl">${levelOptions(level)}</select></div>
        <div class="row mt"><button class="btn primary" id="b">${icon('play', 16)} Phrases intégrées</button>
        <button class="btn" id="a" ${aiOn ? '' : 'disabled'}>${icon('sparkle', 16)} Phrases générées par l'IA</button></div></div>`);
    $('#b', el).onclick = () => start('builtin', $('#lvl', el).value);
    $('#a', el).onclick = () => start('ai', $('#lvl', el).value);
  };
  const run = (sents, lvl) => {
    let i = 0, total = 0;
    const show = () => {
      if (i >= sents.length) {
        mount(el, html`<div class="ex-wrap"><div class="card pad-lg center"><div class="tag">Dictée terminée</div>
          <div class="score-big" style="margin:12px 0">${pct(total / sents.length)}</div><p class="muted">des mots correctement écrits</p>
          <div class="row" style="justify-content:center"><button class="btn" id="again">Nouvelle dictée</button><a class="btn primary" href="#/listening">Terminer</a></div></div></div>`);
        $('#again', el).onclick = setup;
        refreshChrome();
        return;
      }
      const s = sents[i];
      mount(el, html`<div class="ex-wrap">
        <div class="ex-top"><a class="btn ghost icon sm" href="#/listening">${icon('x', 18)}</a><div class="bar"><span style="width:${(i / sents.length) * 100}%"></span></div><span class="muted" style="font-size:.85rem">${i + 1}/${sents.length}</span></div>
        <div class="card ex-card center">
          <div class="row" style="justify-content:center;gap:18px"><button class="big-play" id="play" title="Écouter">${icon('play', 30)}</button>
            <button class="btn" id="slow">${icon('turtle', 16)} Lentement</button></div>
          <input class="input answer-input mt" id="ans" placeholder="Écrivez ce que vous entendez…" autocomplete="off" spellcheck="false">
          <div id="res" style="text-align:left"></div>
          <div class="ex-actions"><span class="faint" style="font-size:.8rem">${raw('<kbd>Entrée</kbd> valider · <kbd>Ctrl</kbd>+<kbd>Espace</kbd> réécouter')}</span><button class="btn primary" id="go">Vérifier</button></div>
        </div></div>`);
      const play = (rate) => speak(s.en, { rate });
      $('#play', el).onclick = () => play();
      $('#slow', el).onclick = () => play(0.7);
      setTimeout(() => play(), 300);
      const ans = $('#ans', el);
      ans.focus();
      let done = false;
      const check = async () => {
        if (done) { i += 1; return show(); }
        const btn = $('#go', el);
        try {
          const r = await busy(btn, () => post('/listening/record', { kind: 'listening', expected: s.en, answer: ans.value, level: lvl }));
          done = true; total += r.score;
          ans.disabled = true;
          mount($('#res', el), html`<div class="feedback ${r.score >= 0.999 ? 'ok' : r.score >= 0.7 ? 'unsure' : 'ko'}">
            <div class="fb-title">${r.score >= 0.999 ? 'Parfait !' : `${Math.round(r.score * 100)} % des mots`}</div>
            ${diffHtml(r.marks)}<div class="fb-section"><span class="tag">Traduction</span>${s.fr}</div>
            ${s.focus ? html`<div class="fb-section"><span class="tag">À noter</span>${s.focus}</div>` : ''}</div>`);
          btn.textContent = i + 1 < sents.length ? 'Phrase suivante' : 'Voir le bilan';
          btn.focus();
        } catch (e) { mount($('#res', el), errorBox(e)); }
      };
      $('#go', el).onclick = check;
      ans.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { e.preventDefault(); check(); }
        if (e.key === ' ' && e.ctrlKey) { e.preventDefault(); play(); }
      });
    };
    show();
  };
  setup();
  return () => stopSpeaking();
}

// ---------------------------------------------------------------- prononciation
async function pronunciation(el) {
  const aiOn = app.state.ai.configured;
  const load = async (src) => {
    mount(el, loading());
    try {
      const d = src === 'ai' ? await post('/listening/ai-sentences', { level: app.state.settings.level, purpose: 'pronunciation', count: 6 })
        : await get('/listening/pronunciation');
      run(d.sentences);
    } catch (e) { mount(el, html`<div class="card">${errorBox(e)}<a class="btn mt" href="#/listening">Retour</a></div>`); }
  };
  let rec = null;
  const run = (sents) => {
    let i = 0;
    const show = () => {
      const s = sents[i];
      mount(el, html`<div class="crumbs"><a href="#/listening">Écoute</a> › Prononciation</div>
        <div class="page-head"><div><h1>Prononciation</h1><p>Écoutez le modèle, puis lisez la phrase à voix haute.</p></div>
          <div class="row"><button class="btn" id="ai" ${aiOn ? '' : 'disabled'}>${icon('sparkle', 16)} Nouvelles phrases (IA)</button></div></div>
        ${supportNotes()}
        <div class="ex-wrap"><div class="card ex-card center">
          <div class="row between"><span class="badge">${i + 1}/${sents.length}</span>${s.level ? levelBadge(s.level) : ''}</div>
          <div class="ex-prompt" style="justify-content:center;margin:18px 0 6px"><span>${s.en}</span></div>
          <div class="muted">${s.fr}</div>
          ${s.focus ? html`<div class="alert info mt" style="text-align:left"><span class="ico">${icon('target', 17)}</span><div>${s.focus}</div></div>` : ''}
          <div class="row mt" style="justify-content:center;gap:24px">
            <div class="center"><button class="big-play" id="model" title="Écouter le modèle">${icon('volume', 28)}</button><div class="faint mt-s" style="font-size:.8rem">Modèle</div></div>
            <div class="center"><button class="mic-btn" id="mic" ${sttSupported ? '' : 'disabled'} title="Parler">${icon('mic', 30)}</button><div class="faint mt-s" style="font-size:.8rem" id="micl">Appuyez puis parlez</div></div>
          </div>
          <div class="transcript mt" id="tr"></div>
          <div id="res" style="text-align:left"></div>
          <div class="ex-actions"><button class="btn ghost" id="prev" ${i ? '' : 'disabled'}>${icon('left', 16)} Précédente</button>
            <button class="btn primary" id="next">${i + 1 < sents.length ? 'Suivante' : 'Recommencer'} ${icon('right', 16)}</button></div>
        </div>
        <p class="faint center mt" style="font-size:.82rem">${icon('info', 13)} L'outil vérifie si chaque mot est reconnu par la reconnaissance vocale du navigateur. C'est un bon indicateur d'intelligibilité, mais il n'évalue pas précisément votre accent.</p></div>`);
      $('#model', el).onclick = () => speak(s.en);
      $('#ai', el).onclick = () => load('ai');
      $('#prev', el).onclick = () => { i -= 1; show(); };
      $('#next', el).onclick = () => { i = (i + 1) % sents.length; show(); };
      const mic = $('#mic', el);
      mic.onclick = async () => {
        if (rec) { rec.stop(); return; }
        stopSpeaking();
        mic.classList.add('recording');
        $('#micl', el).textContent = 'Je vous écoute… (cliquez pour arrêter)';
        $('#tr', el).textContent = '';
        mount($('#res', el), '');
        rec = listen({ onInterim: (t) => { $('#tr', el).textContent = t; } });
        try {
          const r = await rec.promise;
          if (!r.transcript) throw new Error("Je n'ai rien entendu. Réessayez en parlant plus près du micro.");
          $('#tr', el).textContent = '« ' + r.transcript + ' »';
          const res = await post('/listening/record', { kind: 'speaking', expected: s.en, answer: r.transcript, alternatives: r.alternatives, level: s.level });
          mount($('#res', el), html`<div class="feedback ${res.score >= 0.95 ? 'ok' : res.score >= 0.7 ? 'unsure' : 'ko'}">
            <div class="fb-title">${res.score >= 0.95 ? 'Très clair !' : res.score >= 0.7 ? 'Presque — quelques mots mal compris' : 'Plusieurs mots non reconnus'} · ${Math.round(res.score * 100)} %</div>
            ${diffHtml(res.marks)}
            ${res.score < 0.95 ? html`<div class="fb-section muted">Les mots en rouge n'ont pas été reconnus : réécoutez le modèle en vous concentrant sur eux.</div>` : ''}</div>`);
          refreshChrome();
        } catch (e) {
          mount($('#res', el), html`<div class="alert warn mt"><span class="ico">${icon('alert', 18)}</span><div>${e.message}</div></div>`);
        } finally {
          rec = null;
          if (mic.isConnected) { mic.classList.remove('recording'); $('#micl', el).textContent = 'Appuyez puis parlez'; }
        }
      };
    };
    show();
  };
  await load('builtin');
  return () => { if (rec) rec.stop(); stopSpeaking(); };
}

// ---------------------------------------------------------------- dialogues
async function dialoguePage(el, id) {
  mount(el, loading());
  const d = await get('/listening/dialogue/' + id);
  await voicesReady;
  const genders = {};
  (d.speakers || []).forEach((s) => (genders[s.name] = s.gender));
  let showText = false;
  let stop = false;
  mount(el, html`<div class="crumbs"><a href="#/listening">Écoute</a> › ${d.title}</div>
    <div class="page-head"><div><h1>${d.title}</h1><p>${levelBadge(d.level)} ${d.context_fr}</p></div></div>
    ${supportNotes()}
    <div class="card"><div class="row"><button class="btn primary" id="play">${icon('play', 16)} Écouter le dialogue</button>
      <button class="btn" id="slow">${icon('turtle', 16)} Lentement</button><button class="btn ghost" id="stop">${icon('stop', 16)} Arrêter</button>
      <span class="spacer"></span><button class="btn ghost" id="toggle">${icon('eye', 16)} Afficher la transcription</button></div>
      <div id="lines" class="mt" hidden></div></div>
    <div class="card pad-lg mt"><h2>Questions</h2><p class="muted" style="font-size:.9rem">Essayez de répondre sans lire la transcription.</p><div id="qs"></div></div>`);
  const drawLines = (active = -1) => mount($('#lines', el), html`${d.lines.map((l, i) => html`<div class="line ${i === active ? 'playing' : ''}"><span class="sp">${l.speaker}</span><span>${l.text}</span></div>`)}`);
  drawLines();
  const play = async (rate) => {
    stop = false;
    for (let i = 0; i < d.lines.length; i++) {
      if (stop || !el.isConnected) break;
      drawLines(i);
      await speak(d.lines[i].text, { gender: genders[d.lines[i].speaker] || (i % 2 ? 'male' : 'female'), rate });
      await new Promise((r) => setTimeout(r, 250));
    }
    drawLines();
  };
  $('#play', el).onclick = () => play();
  $('#slow', el).onclick = () => play(0.75);
  $('#stop', el).onclick = () => { stop = true; stopSpeaking(); };
  $('#toggle', el).onclick = () => { showText = !showText; $('#lines', el).hidden = !showText; };
  questionsForm($('#qs', el), d, `/listening/dialogue/${id}/submit`, () => { $('#lines', el).hidden = false; showText = true; });
  return () => { stop = true; stopSpeaking(); };
}
