// Conversation avec le professeur IA : modes naturel / professeur, 3 personnalités, corrections, bilan.
import { del, get, post } from '../api.js';
import { app, refreshChrome } from '../app.js';
import { $, $$, busy, confirmDialog, errorBox, html, icon, levelOptions, loading, modal, mount, plural, raw, timeAgo, toast } from '../ui.js';
import { listen, speak, stopSpeaking, sttSupported, ttsSupported } from '../speech.js';

const PERSONA_DESC = {
  kind: 'Patiente et encourageante, elle simplifie quand c\'est nécessaire.',
  native: 'Un ami britannique : expressions naturelles, ton détendu, avis personnels.',
  strict: 'Vous pousse à développer vos réponses et à utiliser des structures plus riches.',
};
const MODE_DESC = {
  natural: ['Conversation naturelle', 'Discussion fluide sans interruption. Vos erreurs sont relevées discrètement et présentées dans le bilan final.'],
  teacher: ['Mode professeur', 'Chaque erreur est corrigée immédiatement, avec l\'explication en français et un exemple.'],
};
const CAT_FR = { grammar: 'grammaire', tense: 'temps', vocabulary: 'vocabulaire', spelling: 'orthographe', word_order: 'ordre des mots', preposition: 'préposition', article: 'article', other: 'autre' };

export async function render(el, params) {
  const id = params[0] ? +params[0] : null;
  mount(el, html`<div class="chat-layout" id="cl">
    <aside class="chat-side"><div class="side-head"><a class="btn primary block" href="#/chat">${icon('plus', 16)} Nouvelle conversation</a></div><div class="chat-list" id="list"></div></aside>
    <section class="chat-main" id="main">${loading()}</section></div>`);
  const list = await get('/chat');
  drawList(el, list.sessions, id);
  if (id) return conversation(el, id, list);
  return setup(el, list);
}

function drawList(el, sessions, active) {
  mount($('#list', el), sessions.length ? html`${sessions.map((s) => html`<a class="chat-item ${s.id === active ? 'active' : ''}" href="#/chat/${s.id}">
    <div class="ci-title">${s.title}</div><div class="ci-meta">${app.state.personas[s.persona]?.name || ''} · ${s.mode === 'teacher' ? 'prof' : 'naturel'} · ${plural(s.n, 'message')} · ${timeAgo(s.updated)}</div></a>`)}`
    : html`<div class="faint" style="padding:12px;font-size:.88rem">Vos conversations apparaîtront ici.</div>`);
}

function avatar(persona) {
  const name = app.state.personas[persona]?.name || '?';
  return html`<div class="avatar ${persona}">${name.replace('Professor ', '')[0]}</div>`;
}

// ---------------------------------------------------------------- nouvelle conversation
function setup(el, list) {
  const s = app.state.settings;
  const aiOn = app.state.ai.configured;
  let mode = s.chat_mode || 'natural';
  let persona = s.chat_persona || 'kind';
  let topic = list.topics[0];
  const main = $('#main', el);
  const draw = () => {
    mount(main, html`<div class="chat-scroll"><div style="max-width:860px;margin:0 auto">
      <h1>Conversation avec votre professeur IA</h1>
      <p class="muted">Discutez librement en anglais. L'IA s'adapte à votre niveau, garde le fil de la conversation et relève vos erreurs.</p>
      ${aiOn ? '' : html`<div class="alert info mb"><span class="ico">${icon('key', 18)}</span><div><div class="title">Une clé API Gemini est nécessaire</div>
        <p>La conversation utilise l'IA Google Gemini. Ajoutez votre clé (gratuite) dans les paramètres pour l'activer.</p><a class="btn sm primary mt-s" href="#/settings">Configurer Gemini</a></div></div>`}
      <h3 class="mt">1. Mode</h3>
      <div class="grid g2">${Object.entries(MODE_DESC).map(([k, [t, d]]) => html`<button class="choice ${mode === k ? 'on' : ''}" data-mode="${k}">
        <div class="ico-tile">${icon(k === 'natural' ? 'chat' : 'book', 18)}</div><div><b>${t}</b><small>${d}</small></div></button>`)}</div>
      <h3 class="mt">2. Votre interlocuteur</h3>
      <div class="grid g3">${Object.entries(app.state.personas).map(([k, p]) => html`<button class="choice ${persona === k ? 'on' : ''}" data-persona="${k}">
        ${avatar(k)}<div><b>${p.name}</b><small style="font-weight:600;color:var(--text)">${p.label}</small><small>${PERSONA_DESC[k]}</small></div></button>`)}</div>
      <h3 class="mt">3. Sujet</h3>
      <div class="chips">${list.topics.map((t) => html`<button class="chip ${topic === t ? 'on' : ''}" data-topic="${t}">${t}</button>`)}</div>
      <input class="input mt-s" id="custom" placeholder="… ou proposez votre propre sujet (en anglais ou en français)">
      <div class="row mt" style="align-items:end">
        <div class="field"><label>Niveau de langue de l'IA</label><select class="input" id="lvl">${levelOptions(s.level || 'B1')}</select></div>
        <span class="spacer"></span>
        <button class="btn primary lg" id="start" ${aiOn ? '' : 'disabled'}>${icon('chat', 18)} Commencer la conversation</button>
      </div><div id="err" class="mt"></div>
    </div></div>`);
    $$('[data-mode]', main).forEach((b) => (b.onclick = () => { mode = b.dataset.mode; draw(); }));
    $$('[data-persona]', main).forEach((b) => (b.onclick = () => { persona = b.dataset.persona; draw(); }));
    $$('[data-topic]', main).forEach((b) => (b.onclick = () => { topic = b.dataset.topic; $('#custom', main).value = ''; $$('[data-topic]', main).forEach((x) => x.classList.toggle('on', x === b)); }));
    $('#start', main).onclick = async (e) => {
      const custom = $('#custom', main).value.trim();
      try {
        const r = await busy(e.currentTarget, () => post('/chat', { mode, persona, topic: custom || topic, level: $('#lvl', main).value }), 'Connexion au professeur…');
        location.hash = '#/chat/' + r.session.id;
      } catch (err) { mount($('#err', main), errorBox(err)); }
    };
  };
  draw();
}

// ---------------------------------------------------------------- conversation
async function conversation(el, id, list) {
  const main = $('#main', el);
  let data;
  try { data = await get('/chat/' + id); } catch (e) { mount(main, html`<div class="chat-scroll">${errorBox(e)}</div>`); return; }
  const s = data.session;
  const msgs = data.messages;
  const aiOn = app.state.ai.configured;
  let autoSpeak = localStorage.getItem('chat-autospeak') === '1';
  let rec = null;
  let sending = false;
  const p = app.state.personas[s.persona];

  mount(main, html`
    <div class="chat-head">
      <button class="btn ghost icon sm" id="side" title="Conversations" style="display:none">${icon('list', 18)}</button>
      <div class="who">${avatar(s.persona)}<div style="min-width:0"><b>${p?.name}</b> <span class="faint" style="font-size:.82rem">· ${p?.label}</span>
        <div class="faint" style="font-size:.8rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${s.topic}</div></div></div>
      <div class="seg" title="Mode de correction"><button data-mode="natural" class="${s.mode === 'natural' ? 'on' : ''}">Naturel</button><button data-mode="teacher" class="${s.mode === 'teacher' ? 'on' : ''}">Professeur</button></div>
      <select class="input" id="persona" style="width:auto">${Object.entries(app.state.personas).map(([k, v]) => html`<option value="${k}" ${k === s.persona ? raw('selected') : ''}>${v.name}</option>`)}</select>
      <select class="input" id="lvl" style="width:auto" title="Niveau de langue">${levelOptions(s.level).map((o) => o)}</select>
      ${ttsSupported ? html`<button class="btn ghost icon sm ${autoSpeak ? 'on' : ''}" id="autos" title="Lecture automatique des réponses">${icon('volume', 17)}</button>` : ''}
      <button class="btn sm primary" id="recap">${icon('trophy', 15)} ${s.recap ? 'Bilan' : 'Terminer et bilan'}</button>
      <button class="btn ghost icon sm" id="del" title="Supprimer la conversation">${icon('trash', 16)}</button>
    </div>
    <div class="chat-scroll" id="scroll"><div class="msgs" id="msgs"></div></div>
    <div class="composer"><div id="hints" class="hints"></div>
      <div class="composer-inner">
        <button class="btn ghost icon" id="hint" title="Besoin d'aide pour répondre ?">${icon('bulb', 19)}</button>
        ${sttSupported ? html`<button class="btn ghost icon" id="mic" title="Dicter (reconnaissance vocale)">${icon('mic', 19)}</button>` : ''}
        <textarea class="input" id="ta" rows="1" placeholder="${aiOn ? 'Écrivez en anglais… (Entrée pour envoyer, Maj+Entrée pour aller à la ligne)' : 'Configurez Gemini dans les paramètres pour converser'}" ${aiOn ? '' : 'disabled'}></textarea>
        <button class="btn primary icon" id="send" title="Envoyer" ${aiOn ? '' : 'disabled'}>${icon('send', 18)}</button>
      </div></div>`);
  $('#lvl', main).style.maxWidth = '200px';
  if (window.innerWidth <= 820) {
    $('#side', main).style.display = '';
    $('#side', main).onclick = () => $('#cl', el).classList.toggle('show-side');
  }
  const box = $('#msgs', main);
  const scroll = $('#scroll', main);
  const toBottom = () => { scroll.scrollTop = scroll.scrollHeight; };

  const corrHtml = (m) => {
    const meta = m.meta;
    if (!meta) return '';
    if (s.mode !== 'teacher') return '';
    const c = meta.corrections || [];
    if (!c.length && !meta.better_version) return html`<div class="corr-box clean">${icon('check', 14)} Aucune erreur</div>`;
    return html`<div class="corr-box">${c.map((x) => html`<div class="corr">
      <div class="fix"><del>${x.original}</del> → <ins>${x.corrected}</ins> <span class="badge">${CAT_FR[x.category] || x.category}</span></div>
      ${x.explanation_fr ? html`<div class="why">${x.explanation_fr}</div>` : ''}${x.example ? html`<div class="eg">Ex. : ${x.example}</div>` : ''}</div>`)}
      ${meta.better_version ? html`<div class="better mt-s">${icon('sparkle', 13)} Plus naturel : <b>${meta.better_version}</b></div>` : ''}</div>`;
  };
  const msgHtml = (m, i) => m.role === 'user'
    ? html`<div class="msg user" data-i="${i}"><div class="col"><div class="bubble">${m.content}</div>${corrHtml(m)}</div></div>`
    : html`<div class="msg model" data-i="${i}">${avatar(s.persona)}<div class="col"><div class="bubble">${m.content}</div>
        <div class="tools">${ttsSupported ? html`<button class="btn ghost icon sm" data-say="${i}" title="Écouter">${icon('volume', 15)}</button>` : ''}
        <button class="btn ghost icon sm" data-tr="${i}" title="Traduire en français">${icon('translate', 15)}</button></div><div class="tr-zone"></div></div></div>`;
  const drawAll = () => {
    mount(box, html`${msgs.map(msgHtml)}`);
    const last = msgs[msgs.length - 1];
    if (last && last.role === 'user' && !last.meta) showError({ message: "Ce message n'a pas encore reçu de réponse." }, true);
    toBottom();
  };
  const showError = (err, retry) => {
    $$('.chat-err', box).forEach((x) => x.remove());
    const d = document.createElement('div');
    d.className = 'chat-err';
    mount(d, errorBox(err.info ? err : { message: err.message, isAI: false }, { retry }));
    box.appendChild(d);
    const r = d.querySelector('[data-retry]');
    if (r) r.onclick = () => { d.remove(); doSend(null, true); };
    toBottom();
  };
  drawAll();

  on(box);
  function on(root) {
    root.addEventListener('click', async (e) => {
      const sb = e.target.closest('[data-say]');
      if (sb) return speak(msgs[+sb.dataset.say].content);
      const tb = e.target.closest('[data-tr]');
      if (tb) {
        const zone = tb.closest('.col').querySelector('.tr-zone');
        if (zone.innerHTML) { zone.innerHTML = ''; return; }
        try {
          const r = await busy(tb, () => post('/translate', { text: msgs[+tb.dataset.tr].content }));
          mount(zone, html`<div class="translation">${r.translation}${r.notes_fr ? html`<div class="faint" style="font-size:.82rem;margin-top:4px">${r.notes_fr}</div>` : ''}</div>`);
        } catch (err) { toast(err.message, 'bad'); }
      }
    });
  }

  const typing = () => {
    const t = document.createElement('div');
    t.className = 'msg model';
    t.id = 'typing';
    t.innerHTML = avatar(s.persona).s + '<div class="bubble" style="padding:0"><div class="typing"><i></i><i></i><i></i></div></div>';
    box.appendChild(t);
    toBottom();
  };
  const ta = $('#ta', main);
  const autosize = () => { ta.style.height = 'auto'; ta.style.height = Math.min(180, ta.scrollHeight + 2) + 'px'; };
  ta.addEventListener('input', autosize);

  async function doSend(text, retry = false) {
    if (sending) return;
    sending = true;
    $('#send', main).disabled = true;
    mount($('#hints', main), '');
    $$('.chat-err', box).forEach((x) => x.remove());
    if (!retry) {
      msgs.push({ role: 'user', content: text, meta: null });
      box.insertAdjacentHTML('beforeend', msgHtml(msgs[msgs.length - 1], msgs.length - 1).s);
    }
    typing();
    try {
      const r = retry ? await post(`/chat/${id}/retry`) : await post(`/chat/${id}/message`, { text });
      msgs[msgs.length - 1] = r.user_message;
      msgs.push(r.reply);
      $('#typing')?.remove();
      const userEl = box.querySelector(`[data-i="${msgs.length - 2}"]`);
      if (userEl) userEl.outerHTML = msgHtml(r.user_message, msgs.length - 2).s;
      box.insertAdjacentHTML('beforeend', msgHtml(r.reply, msgs.length - 1).s);
      toBottom();
      if (autoSpeak) speak(r.reply.content);
      refreshChrome();
      get('/chat').then((l) => drawList(el, l.sessions, id)).catch(() => {});
    } catch (err) {
      $('#typing')?.remove();
      showError(err, true);
    } finally {
      sending = false;
      $('#send', main).disabled = false;
      ta.focus();
    }
  }
  const send = () => {
    const text = ta.value.trim();
    if (!text || sending) return;
    ta.value = '';
    autosize();
    doSend(text);
  };
  $('#send', main).onclick = send;
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } });
  if (aiOn) ta.focus();

  $$('[data-mode]', main).forEach((b) => (b.onclick = async () => {
    s.mode = b.dataset.mode;
    $$('[data-mode]', main).forEach((x) => x.classList.toggle('on', x === b));
    await post('/chat/' + id, { mode: s.mode });
    drawAll();
    toast(s.mode === 'teacher' ? 'Mode professeur : vos erreurs sont corrigées au fil de la conversation.' : 'Mode naturel : les erreurs seront présentées dans le bilan.');
  }));
  $('#persona', main).onchange = async (e) => {
    await post('/chat/' + id, { persona: e.target.value });
    toast(`Vous discutez maintenant avec ${app.state.personas[e.target.value].name}.`);
    render(el, [String(id)]);
  };
  $('#lvl', main).onchange = async (e) => { s.level = e.target.value; await post('/chat/' + id, { level: s.level }); toast('Niveau de la conversation : ' + s.level); };
  const autos = $('#autos', main);
  if (autos) {
    autos.style.color = autoSpeak ? 'var(--accent-text)' : '';
    autos.onclick = () => { autoSpeak = !autoSpeak; localStorage.setItem('chat-autospeak', autoSpeak ? '1' : '0'); autos.style.color = autoSpeak ? 'var(--accent-text)' : ''; toast(autoSpeak ? 'Les réponses seront lues à voix haute.' : 'Lecture automatique désactivée.'); };
  }
  $('#del', main).onclick = async () => {
    if (!(await confirmDialog('Supprimer cette conversation ?', 'Les messages seront définitivement effacés (les statistiques déjà comptées restent).', { okLabel: 'Supprimer', danger: true }))) return;
    await del('/chat/' + id);
    location.hash = '#/chat';
  };
  $('#hint', main).onclick = async (e) => {
    try {
      const r = await busy(e.currentTarget, () => post(`/chat/${id}/hint`));
      mount($('#hints', main), html`${r.suggestions.map((h) => html`<button class="hint-item" data-h="${h.en}">${h.en}<small>${h.fr}</small></button>`)}`);
      $$('[data-h]', main).forEach((b) => (b.onclick = () => { ta.value = b.dataset.h; autosize(); ta.focus(); mount($('#hints', main), ''); }));
    } catch (err) { toast(err.message, 'bad'); }
  };
  const mic = $('#mic', main);
  if (mic) mic.onclick = async () => {
    if (rec) { rec.stop(); return; }
    stopSpeaking();
    mic.classList.add('recording');
    const before = ta.value;
    rec = listen({ onInterim: (t) => { ta.value = (before ? before + ' ' : '') + t; autosize(); }, maxMs: 30000 });
    try {
      const r = await rec.promise;
      if (r.transcript) ta.value = (before ? before + ' ' : '') + r.transcript;
    } catch (err) { toast(err.message, 'bad'); }
    finally { rec = null; mic.classList.remove('recording'); autosize(); ta.focus(); }
  };
  $('#recap', main).onclick = (e) => showRecap(id, s, e.currentTarget, msgs.filter((m) => m.role === 'user').length);
  return () => { if (rec) rec.stop(); stopSpeaking(); };
}

async function showRecap(id, s, btn, nUser) {
  let recap = s.recap;
  if (!recap || (recap.stats && recap.stats.messages) !== nUser) {
    try { recap = (await busy(btn, () => post(`/chat/${id}/recap`), 'Analyse…')).recap; s.recap = recap; }
    catch (e) { toast(e.message, 'bad', 5000); return; }
  }
  const st = recap.stats || {};
  const m = modal(html`<div class="modal-head"><h2>${icon('trophy', 20)} Bilan de la conversation</h2><button class="btn ghost icon" data-close>${icon('x', 18)}</button></div>
    <div class="grid g3 mb">
      <div class="card tile"><div class="label">Messages</div><div class="value">${st.messages ?? '—'}</div></div>
      <div class="card tile"><div class="label">Sans erreur</div><div class="value">${st.messages ? Math.round(((st.messages - st.with_errors) / st.messages) * 100) + ' %' : '—'}</div></div>
      <div class="card tile"><div class="label">Niveau observé</div><div class="value">${recap.level_estimate || '—'}</div></div>
    </div>
    <p>${recap.summary_fr}</p>
    ${(recap.strengths_fr || []).length ? html`<h3>${icon('star', 16)} Points forts</h3><ul>${recap.strengths_fr.map((x) => html`<li>${x}</li>`)}</ul>` : ''}
    ${(recap.recurring_errors || []).length ? html`<h3>${icon('target', 16)} À travailler</h3>${recap.recurring_errors.map((r) => html`<div class="corr"><b>${r.pattern_fr}</b><div class="why">${r.explanation_fr}</div>
      ${(r.examples || []).map((x) => html`<div class="eg">${x}</div>`)}</div>`)}` : ''}
    ${(recap.vocabulary || []).length ? html`<h3 class="mt">${icon('cards', 16)} Vocabulaire utile</h3><div class="stack" style="gap:6px">${recap.vocabulary.map((v, i) => html`<div class="row between nowrap" style="border-bottom:1px dashed var(--border);padding-bottom:6px">
      <div><b>${v.word}</b> — ${v.translation}<div class="faint" style="font-size:.85rem">${v.example}</div></div><button class="btn sm" data-v="${i}">${icon('plus', 14)}</button></div>`)}</div>` : ''}
    ${recap.advice_fr ? html`<div class="alert info mt"><span class="ico">${icon('bulb', 18)}</span><div><div class="title">Conseil pour la prochaine fois</div><p>${recap.advice_fr}</p></div></div>` : ''}
    ${(recap.corrections || []).length ? html`<details class="mt"><summary style="cursor:pointer;font-weight:600">Toutes les corrections (${recap.corrections.length})</summary>
      ${recap.corrections.map((x) => html`<div class="corr"><div class="fix"><del>${x.original}</del> → <ins>${x.corrected}</ins></div><div class="why">${x.explanation_fr}</div></div>`)}</details>` : ''}
    <div class="row mt" style="justify-content:flex-end"><a class="btn" href="#/chat" data-close>Nouvelle conversation</a><button class="btn primary" data-close>Continuer à discuter</button></div>`, { wide: true });
  $$('[data-v]', m.el).forEach((b) => (b.onclick = async () => {
    const v = recap.vocabulary[+b.dataset.v];
    try {
      const r = await post('/vocab/cards', { word: v.word, translation: v.translation, example: v.example, category: 'custom', source: 'chat' });
      b.outerHTML = `<span class="badge good">${r.existing ? 'Déjà présent' : 'Ajouté'}</span>`;
      refreshChrome();
    } catch (e) { toast(e.message, 'bad'); }
  }));
  btn.innerHTML = icon('trophy', 15).s + ' Bilan';
}
