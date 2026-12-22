// Moteur d'exercices : question → réponse → correction détaillée → suivant → bilan.
import { post } from '../api.js';
import { $, $$, busy, errorBox, html, icon, mount, plural, promptHtml, raw, toast } from '../ui.js';
import { speak, ttsSupported } from '../speech.js';
import { refreshChrome } from '../app.js';

const EN_FORMATS = new Set(['gap', 'mcq', 'conjugate', 'correct', 'build', 'rephrase', 'translate_en_fr']);

/**
 * items : exercices publics (sans réponse) ; opts : {title, sessionKind, onExit, onRestart(items)}
 * Options « Mes cours » : checkPath (route de correction), onComplete(results) (remplace le bilan),
 * quitExits (quitter ne clôt pas la série : on reprendra plus tard).
 */
export async function runExercises(el, items, opts = {}) {
  let session = null;
  try { session = (await post('/session/start', { kind: opts.sessionKind || 'grammar', title: opts.title || 'Exercices' })).id; } catch { /* */ }
  let idx = 0;
  const results = [];
  let keyHandler = null;

  const finish = () => {
    document.removeEventListener('keydown', keyHandler);
    if (opts.onComplete) { refreshChrome(); return opts.onComplete(results); }
    const ok = results.filter((r) => r.correct).length;
    const xp = results.reduce((a, r) => a + (r.xp || 0), 0);
    const wrong = results.filter((r) => !r.correct);
    const pctv = results.length ? Math.round((ok / results.length) * 100) : 0;
    mount(el, html`<div class="ex-wrap"><div class="card pad-lg center">
      <div class="tag">${opts.title || 'Série terminée'}</div>
      <div class="score-big" style="margin:14px 0 6px;color:${pctv >= 80 ? 'var(--good)' : pctv >= 50 ? 'var(--warn)' : 'var(--bad)'}">${ok}/${results.length}</div>
      <p class="muted">${pctv >= 90 ? 'Excellent travail !' : pctv >= 70 ? 'Très bien, continuez comme ça.' : pctv >= 50 ? 'Pas mal ! Revoyez les erreurs ci-dessous.' : 'Ce point mérite encore un peu de travail : relisez la fiche et recommencez.'} · +${xp} XP</p>
      ${wrong.length ? html`<div style="text-align:left" class="mt"><h3>À retenir</h3>
        ${wrong.map((r) => html`<div class="corr"><div>${promptHtml(r.item.prompt)}</div>
          <div class="fix"><del>${r.answer || '(vide)'}</del> → <ins>${r.res.answer}</ins></div>
          ${r.res.explanation_fr ? html`<div class="why">${r.res.explanation_fr}</div>` : ''}</div>`)}</div>` : ''}
      <div class="row mt" style="justify-content:center">
        ${wrong.length && opts.onRestart ? html`<button class="btn" id="redo">${icon('redo', 16)} Refaire mes erreurs</button>` : ''}
        ${opts.onMore ? html`<button class="btn primary" id="more">${icon('sparkle', 16)} Nouvelle série</button>` : ''}
        <button class="btn ${opts.onMore ? '' : 'primary'}" id="exit">Terminer</button>
      </div></div></div>`);
    $('#exit', el).onclick = () => opts.onExit && opts.onExit();
    const redo = $('#redo', el);
    if (redo) redo.onclick = () => opts.onRestart(wrong.map((r) => r.item));
    const more = $('#more', el);
    if (more) more.onclick = () => opts.onMore();
    refreshChrome();
  };

  const show = () => {
    if (idx >= items.length) return finish();
    const it = items[idx];
    const multiGap = (it.prompt.match(/_{3,}/g) || []).length > 1;
    const isMcq = it.format === 'mcq' && it.options.length;
    const canSpeak = ttsSupported && EN_FORMATS.has(it.format) && it.format !== 'translate_fr_en';
    mount(el, html`<div class="ex-wrap">
      <div class="ex-top">
        <button class="btn ghost icon sm" id="quit" title="Quitter">${icon('x', 18)}</button>
        <div class="bar"><span style="width:${(idx / items.length) * 100}%"></span></div>
        <span class="muted" style="font-size:.85rem;font-weight:600">${idx + 1}/${items.length}</span>
      </div>
      <div class="card ex-card">
        <div class="ex-format"><span class="badge accent">${it.format_label}</span><span class="badge">${it.topic_title}</span>
          ${it.level ? html`<span class="badge">${it.level}</span>` : ''}${it.difficulty ? html`<span class="badge" title="Difficulté ${it.difficulty}/3">${'●'.repeat(it.difficulty)}${'○'.repeat(3 - it.difficulty)}</span>` : ''}${it.id.startsWith('ai:') ? html`<span class="badge">${icon('sparkle', 12)} IA</span>` : ''}</div>
        <div class="ex-instruction">${it.instruction}${multiGap ? ' (séparez les réponses par une virgule)' : ''}</div>
        <div class="ex-prompt"><span class="txt">${promptHtml(it.prompt)}</span>
          ${canSpeak ? html`<button class="btn ghost icon sm" id="say" title="Écouter">${icon('volume', 17)}</button>` : ''}</div>
        <div id="answer-zone">
          ${isMcq ? html`<div class="options">${it.options.map((o, i) => html`<button class="option" data-opt="${o}"><span class="key">${i + 1}</span><span>${o}</span></button>`)}</div>`
            : it.long ? html`<textarea class="input answer-input" id="ans" rows="3" autocomplete="off" spellcheck="false" placeholder="Votre réponse… (Ctrl + Entrée pour valider)"></textarea>`
            : html`<input class="input answer-input" id="ans" autocomplete="off" spellcheck="false" placeholder="${it.format === 'translate_en_fr' ? 'Votre traduction en français…' : 'Votre réponse…'}">`}
        </div>
        <div id="fb"></div>
        <div class="ex-actions">
          <span class="faint" style="font-size:.8rem">${isMcq ? raw('Touches <kbd>1</kbd>–<kbd>4</kbd>') : it.long ? raw('<kbd>Ctrl</kbd> + <kbd>Entrée</kbd> pour valider') : raw('<kbd>Entrée</kbd> pour valider')}</span>
          <div class="row"><button class="btn ghost" id="skip">Je ne sais pas</button><button class="btn primary" id="go">Valider</button></div>
        </div>
      </div></div>`);
    const input = $('#ans', el);
    if (input) input.focus();
    let chosen = null;
    let answered = false;
    if ($('#say', el)) $('#say', el).onclick = () => speak(it.prompt.replace(/_{3,}/g, '…').replace(/\s\/\s/g, ', '));
    $('#quit', el).onclick = () => {
      document.removeEventListener('keydown', keyHandler);
      if (opts.quitExits || !results.length) return opts.onExit && opts.onExit();
      finish();
    };
    $$('.option', el).forEach((b) => (b.onclick = () => {
      if (answered) return;
      $$('.option', el).forEach((x) => x.classList.remove('sel'));
      b.classList.add('sel');
      chosen = b.dataset.opt;
      submit();
    }));

    const submit = async (skip = false) => {
      if (answered) return next();
      const answer = skip ? '' : isMcq ? chosen : input.value.trim();
      if (!skip && !answer) { (input || el).focus(); toast('Écrivez une réponse (ou cliquez « Je ne sais pas »).'); return; }
      const goBtn = $('#go', el);
      let res;
      try {
        res = await busy(goBtn, () => post(opts.checkPath || '/exercise/check', { item_id: it.id, answer, session_id: session }),
          it.open && !skip ? 'Correction…' : '');
      } catch (e) {
        mount($('#fb', el), errorBox(e));
        return;
      }
      answered = true;
      results.push({ item: it, answer, res, correct: res.correct, xp: res.xp });
      if (input) input.disabled = true;
      $$('.option', el).forEach((b) => {
        b.disabled = true;
        if (b.dataset.opt === res.answer) b.classList.add('right');
        else if (b.dataset.opt === chosen && !res.correct) b.classList.add('wrong');
      });
      renderFeedback(res, it, answer);
      $('#skip', el).style.display = 'none';
      goBtn.textContent = idx + 1 < items.length ? 'Continuer' : 'Voir le bilan';
      goBtn.focus();
    };
    const next = () => { idx += 1; show(); };

    const renderFeedback = (res, item, answer) => {
      const unsure = res.method === 'uncertain';
      const doubt = res.method === 'ai' && res.uncertain; // Gemini signale lui-même un doute
      const cls = res.correct && !doubt ? 'ok' : unsure || doubt ? 'unsure' : 'ko';
      const alts = (res.accepted || []).filter((a) => a && a !== res.answer).slice(0, 4);
      const minor = res.correct && ['unnatural', 'spelling'].includes(res.error_type);
      mount($('#fb', el), html`<div class="feedback ${cls}">
        <div class="fb-title">${icon(res.correct ? 'check' : unsure ? 'alert' : 'x', 20)}
          ${res.correct ? (res.method === 'ai' ? 'Correct ! (formulation validée par l\'IA)' : 'Correct !') : unsure ? 'À vérifier' : answer ? 'Pas tout à fait' : 'Réponse'}
          ${res.error_label && (minor || (!res.correct && answer)) ? html`<span class="badge ${minor ? 'warn' : 'bad'}">${res.error_label}</span>` : ''}</div>
        ${unsure ? html`<p style="margin:0 0 6px">Votre formulation diffère de la réponse prévue et l'IA n'a pas pu la juger${res.ai_error ? ' (' + res.ai_error.message + ')' : ''}. Comparez avec la correction : si votre phrase est correcte, validez-la.</p>` : ''}
        ${doubt ? html`<p style="margin:0 0 6px">${icon('alert', 14)} <b>Correction incertaine :</b> Gemini n'est pas sûr de son jugement sur cette réponse. Relisez la règle ; si votre réponse est correcte, validez-la vous-même.</p>` : ''}
        ${res.feedback_fr ? html`<div class="fb-section"><span class="tag">${res.correct ? 'Pourquoi c\'est accepté' : 'Pourquoi ce n\'est pas correct'}</span>${res.feedback_fr}</div>` : ''}
        ${!res.correct || res.method === 'ai' ? html`<div class="fb-section"><span class="tag">${res.correct ? 'Réponse de référence' : 'Correction'}</span>
          <span class="expected">${res.answer}</span>${alts.length ? html`<div class="faint" style="font-size:.85rem">Aussi accepté : ${alts.join(' · ')}</div>` : ''}
          ${res.corrected_answer && !res.correct && res.corrected_answer !== res.answer ? html`<div class="muted" style="font-size:.88rem">Votre phrase corrigée : <b>${res.corrected_answer}</b></div>` : ''}</div>` : ''}
        ${res.explanation_fr ? html`<div class="fb-section"><span class="tag">La règle</span>${res.explanation_fr}</div>` : ''}
        ${res.extra_example ? html`<div class="fb-section"><span class="tag">Autre exemple</span><i>${res.extra_example}</i>
          ${ttsSupported ? html`<button class="btn ghost icon sm" id="say-ex" title="Écouter">${icon('volume', 15)}</button>` : ''}</div>` : ''}
        ${res.rework_fr ? html`<div class="fb-section"><span class="tag">À retravailler</span>${res.rework_fr}</div>` : ''}
        ${unsure || doubt || (!res.correct && item.open && answer) ? html`<div class="mt-s"><button class="btn sm" id="override">${icon('check', 14)} Ma réponse était correcte</button></div>` : ''}
      </div>`);
      const sx = $('#say-ex', el);
      if (sx) sx.onclick = () => speak(res.extra_example.replace(/\(.*\)\s*$/, ''));
      const ov = $('#override', el);
      if (ov) ov.onclick = async () => {
        try {
          await post('/exercise/override', { attempt_id: res.attempt_id });
          results[results.length - 1].correct = true;
          ov.replaceWith(Object.assign(document.createElement('span'), { className: 'badge good', textContent: 'Validée — comptée comme juste' }));
        } catch (e) { toast(e.message, 'bad'); }
      };
    };

    $('#go', el).onclick = () => submit();
    $('#skip', el).onclick = () => submit(true);
    if (input) input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (!it.long || e.ctrlKey || e.metaKey)) { e.preventDefault(); submit(); }
    });
    document.removeEventListener('keydown', keyHandler);
    keyHandler = (e) => {
      if (!el.isConnected) return document.removeEventListener('keydown', keyHandler);
      if (answered && e.key === 'Enter' && document.activeElement?.id !== 'go') { e.preventDefault(); next(); return; }
      if (!answered && isMcq && /^[1-4]$/.test(e.key)) { const b = $$('.option', el)[+e.key - 1]; if (b) b.click(); }
    };
    document.addEventListener('keydown', keyHandler);
  };
  show();
  return () => document.removeEventListener('keydown', keyHandler);
}

export function itemsCountLabel(n) { return plural(n, 'exercice'); }
