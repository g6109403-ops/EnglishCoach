// « Mes cours » : importer les photos d'une leçon, la faire analyser par Gemini (une seule fois),
// vérifier le cours détecté, fixer l'objectif, suivre un parcours adaptatif et obtenir un bilan.
import { del, get, post } from '../api.js';
import { app } from '../app.js';
import {
  $, $$, LEVEL_NAMES, LEVELS, busy, confirmDialog, errorBox, html, icon, loading, modal, mount, pct, plural, raw, timeAgo, toast,
} from '../ui.js';
import { runExercises } from './runner.js';

const MAX_FILE = 15 * 1024 * 1024;          // fichier d'origine
const MAX_SIDE = 2000;                       // redimensionnement (texte lisible)
const TARGET_BYTES = 3.5 * 1024 * 1024;      // après compression
const ACCEPT = 'image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp';
const STEPS = ['Importer', 'Analyse', 'Vérifier', 'Objectif', 'Parcours', 'Exercices', 'Bilan'];
const SKILL_LABELS = { know: 'Connaître', use: 'Utiliser', recognize: 'Reconnaître', translate: 'Traduire', build: 'Construire', exceptions: 'Exceptions' };
const BASIS = { explicit: ['Explicite dans le cours', 'good'], inferred: ['Déduite', ''], learner: ['Ajoutée par vous', 'accent'] };
const FORMAT_LABELS = {
  mcq: 'QCM', gap: 'Phrases à trous', conjugate: 'Conjugaison', translate_fr_en: 'Traduction FR → EN', translate_en_fr: 'Traduction EN → FR',
  build: 'Construction', correct: 'Correction d\'erreurs', open: 'Questions ouvertes', situation: 'Mise en situation', rephrase: 'Reformulation', combined: 'Synthèse',
};
const STATUS = { draft: ['À analyser', ''], review: ['À vérifier', 'warn'], goal: ['Objectif à définir', 'warn'], learning: ['En cours', 'accent'], done: ['Objectif atteint', 'good'], revise: ['À réviser', 'warn'] };

export async function render(el, params) {
  if (params[0]) return lessonPage(el, +params[0]);
  return libraryPage(el);
}

// ================================================================ bibliothèque
async function libraryPage(el) {
  mount(el, loading());
  const d = await get('/lessons');
  const aiOn = app.state.ai.configured;
  const card = (l) => {
    const [label, cls] = STATUS[l.status] || ['', ''];
    const prog = l.steps_total ? l.steps_done / l.steps_total : 0;
    return html`<div class="card lesson-card clickable" data-open="${l.id}">
      <div class="lesson-thumb">${l.first_page ? html`<img src="/api/lessons/${l.id}/pages/${l.first_page}/image" alt="" loading="lazy">` : html`<span>${icon('doc', 30)}</span>`}</div>
      <div class="lesson-body">
        <div class="row between nowrap"><h3>${l.title}</h3>
          <button class="btn ghost icon sm" data-del="${l.id}" title="Supprimer cette leçon">${icon('trash', 16)}</button></div>
        <div class="row" style="gap:6px"><span class="badge ${cls}">${label}</span>${l.level ? html`<span class="badge">${l.level}</span>` : ''}
          <span class="faint" style="font-size:.8rem">${plural(l.pages, 'page')} · ${timeAgo(l.updated)}</span></div>
        ${l.steps_total ? html`<div class="mastery mt-s"><div class="bar thin ${prog === 1 ? 'good' : ''}"><span style="width:${prog * 100}%"></span></div>
          <span>${l.steps_done}/${l.steps_total} étapes</span></div>` : ''}
        ${l.final ? html`<div class="faint mt-s" style="font-size:.82rem">Dernière évaluation : ${pct(l.final.weighted)} ${l.final.achieved ? '· objectif atteint' : ''}</div>` : ''}
      </div></div>`;
  };
  mount(el, html`
    <div class="page-head"><div><h1>Mes cours</h1>
      <p>Importez les photos de vos leçons : English Coach les analyse et vous construit un parcours d'entraînement sur mesure.</p></div>
      <button class="btn primary" id="new">${icon('plus', 16)} Nouveau cours</button></div>
    ${aiOn ? '' : html`<div class="alert info mb"><span class="ico">${icon('key', 18)}</span><div><div class="title">Clé Gemini nécessaire</div>
      <p>L'analyse des photos et la création des exercices utilisent Gemini. <a href="#/settings">Configurer la clé</a></p></div></div>`}
    ${d.lessons.length ? html`<div class="lesson-grid">${d.lessons.map(card)}</div>` : html`<div class="card empty">
      <div class="ico-big">${icon('upload', 26)}</div>
      <h2 style="margin:0 0 6px">Révisez vos propres cours</h2>
      <p style="max-width:560px;margin:0 auto 16px">Photographiez votre leçon avec votre téléphone, transférez les photos sur ce PC
        (câble, e-mail, OneDrive, Lien avec Windows…), puis déposez-les ici.</p>
      <div class="howto">${STEPS.map((s, i) => html`<span><b>${i + 1}</b> ${s}</span>`)}</div>
      <button class="btn primary lg mt" id="new2">${icon('upload', 18)} Importer mon premier cours</button></div>`}`);
  const create = async () => { const l = await post('/lessons', {}); app.go('#/lessons/' + l.id); };
  $('#new', el).onclick = create;
  if ($('#new2', el)) $('#new2', el).onclick = create;
  $$('[data-open]', el).forEach((c) => (c.onclick = (e) => { if (!e.target.closest('[data-del]')) app.go('#/lessons/' + c.dataset.open); }));
  $$('[data-del]', el).forEach((b) => (b.onclick = async (e) => {
    e.stopPropagation();
    const ok = await confirmDialog('Supprimer cette leçon ?', 'Les photos, le cours analysé, les exercices et vos résultats pour cette leçon seront définitivement supprimés de cet ordinateur.', { okLabel: 'Supprimer', danger: true });
    if (!ok) return;
    await del('/lessons/' + b.dataset.del);
    toast('Leçon supprimée', 'good');
    libraryPage(el);
  }));
}

// ================================================================ images (traitement local)
function readAsBase64(blob) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(',')[1]);
    r.onerror = () => reject(r.error);
    r.readAsDataURL(blob);
  });
}
const toBlob = (canvas, q) => new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', q));

/** Orientation EXIF, rotation éventuelle, redimensionnement et compression JPEG : tout se fait sur ce PC. */
export async function prepareImage(file, rotate = 0, name = '') {
  const fname = name || file.name || 'image';
  if (file.type && !/^image\/(jpeg|png|webp)$/.test(file.type)) throw new Error(`« ${fname} » : format non accepté (JPG, PNG ou WEBP uniquement).`);
  if (!file.type && !/\.(jpe?g|png|webp)$/i.test(fname)) throw new Error(`« ${fname} » : format non accepté (JPG, PNG ou WEBP uniquement).`);
  if (file.size > MAX_FILE) throw new Error(`« ${fname} » est trop volumineux (${(file.size / 1048576).toFixed(1)} Mo ; 15 Mo maximum).`);
  let bmp;
  try { bmp = await createImageBitmap(file, { imageOrientation: 'from-image' }); } catch { throw new Error(`« ${fname} » : image illisible ou endommagée.`); }
  let scale = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
  const rot = ((rotate % 360) + 360) % 360;
  for (let attempt = 0; attempt < 4; attempt++) {
    const w = Math.round(bmp.width * scale), h = Math.round(bmp.height * scale);
    const swap = rot === 90 || rot === 270;
    const canvas = document.createElement('canvas');
    canvas.width = swap ? h : w;
    canvas.height = swap ? w : h;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.translate(canvas.width / 2, canvas.height / 2);
    ctx.rotate((rot * Math.PI) / 180);
    ctx.drawImage(bmp, -w / 2, -h / 2, w, h);
    let q = 0.85;
    let blob = await toBlob(canvas, q);
    while (blob.size > TARGET_BYTES && q > 0.6) { q -= 0.1; blob = await toBlob(canvas, q); }
    if (blob.size <= TARGET_BYTES) {
      bmp.close && bmp.close();
      return { data: await readAsBase64(blob), name: fname.replace(/\.[^.]+$/, '') + '.jpg', width: canvas.width, height: canvas.height, size: blob.size };
    }
    scale *= 0.8;
  }
  throw new Error(`« ${fname} » reste trop lourde après compression.`);
}

// ================================================================ page d'une leçon
async function lessonPage(el, lid) {
  mount(el, loading());
  let L = await get('/lessons/' + lid);
  let view = null; // section affichée (sinon : selon l'état)
  let cleanup = null;
  const aiOn = () => app.state.ai.configured;

  const autoView = () => {
    if (L.status === 'draft') return 'import';
    if (L.status === 'review') return 'review';
    if (L.status === 'goal') return 'goal';
    if (L.status === 'learning') return 'path';
    return L.result ? 'result' : 'path';
  };
  const stepIndex = (v) => ({ import: 0, review: 2, goal: 3, path: 4, run: 5, result: 6 }[v]);

  const header = () => {
    const cur = stepIndex(view);
    const validated = !!(L.analysis && L.analysis.validated);
    // étape accessible ? étape terminée ?
    const avail = [true, !!L.analysis, !!L.analysis, validated, !!L.plan, !!L.plan, !!L.result];
    const done = [L.pages.length > 0 && !!L.analysis, !!L.analysis, validated, !!L.plan,
      !!L.plan && L.plan.steps.some((s) => s.status === 'done'), !!L.result, L.status === 'done'];
    const target = ['import', 'import', 'review', 'goal', 'path', 'path', 'result'];
    return html`<div class="crumbs"><a href="#/lessons">Mes cours</a> › ${L.title}</div>
      <div class="page-head"><div><h1 id="ltitle">${L.title}</h1>
        <p>${L.analysis && L.analysis.subject_fr ? L.analysis.subject_fr + ' · ' : ''}${plural(L.pages.length, 'page')}${L.goal ? ' · niveau de langue ' + L.goal.level : ''}</p></div>
        <button class="btn sm ghost" id="rename">${icon('verb', 15)} Renommer</button></div>
      <ol class="stepper">${STEPS.map((s, i) => html`<li class="${i === cur ? 'on' : done[i] ? 'done' : ''} ${avail[i] && i !== cur ? 'clickable' : ''}" data-go="${avail[i] ? target[i] : ''}">
        <span class="num">${done[i] && i !== cur ? icon('check', 13) : i + 1}</span><span class="lbl">${s}</span></li>`)}</ol>`;
  };

  const rename = () => {
    const m = modal(html`<div class="modal-head"><h2>Renommer la leçon</h2></div>
      <input class="input" id="nt" value="${L.title}" maxlength="120">
      <div class="row" style="justify-content:flex-end;margin-top:16px"><button class="btn" data-close>Annuler</button>
        <button class="btn primary" id="ok">Enregistrer</button></div>`);
    const save = async () => {
      const t = $('#nt', m.el).value.trim();
      if (!t) return;
      L = await post(`/lessons/${lid}/title`, { title: t });
      m.close();
      draw(view);
    };
    $('#ok', m.el).onclick = save;
    $('#nt', m.el).addEventListener('keydown', (e) => { if (e.key === 'Enter') save(); });
  };

  const draw = async (v) => {
    if (typeof cleanup === 'function') { try { cleanup(); } catch { /* */ } }
    cleanup = null;
    view = v || autoView();
    mount(el, html`${header()}<div id="lbody"></div>`);
    $$('.stepper [data-go]', el).forEach((li) => (li.onclick = () => { if (li.dataset.go) draw(li.dataset.go); }));
    $('#rename', el).onclick = rename;
    const body = $('#lbody', el);
    const fn = { import: importView, review: reviewView, goal: goalView, path: pathView, result: resultView }[view] || pathView;
    cleanup = await fn(body);
    window.scrollTo(0, 0);
  };
  const reload = async (v) => { L = await get('/lessons/' + lid); return draw(v); };
  const setL = (x) => { L = x; };

  // ------------------------------------------------------------ 1-2. importer et analyser
  async function importView(body) {
    const pending = L.pages.filter((p) => !p.analyzed).length;
    const analysed = !!L.analysis;
    mount(body, html`
      <div class="card pad-lg">
        <label class="dropzone" id="drop" tabindex="0">
          <input type="file" id="file" accept="${ACCEPT}" multiple hidden>
          <span class="dz-ico">${icon('upload', 30)}</span>
          <b>Déposez les photos de votre cours ici</b>
          <span class="muted">ou cliquez pour choisir des fichiers sur cet ordinateur</span>
          <span class="faint" style="font-size:.82rem">JPG, PNG ou WEBP · 15 Mo maximum par fichier · ${L.limits.max_pages} pages maximum</span>
        </label>
        <div id="progress" class="mt-s"></div>
        ${L.pages.length ? html`<div class="row between mt"><h3 style="margin:0">${plural(L.pages.length, 'page')} — dans l'ordre de lecture</h3>
          <span class="faint" style="font-size:.84rem">Utilisez les flèches pour changer l'ordre.</span></div>
          <div class="page-grid mt-s">${L.pages.map((p, i) => html`<div class="page-thumb" data-pid="${p.id}">
            <div class="pt-img"><img src="/api/lessons/${lid}/pages/${p.id}/image?v=${p.bytes}" alt="Page ${p.ord}"><span class="pt-num">${p.ord}</span>
              ${p.analyzed ? html`<span class="badge good pt-state">${icon('check', 11)} analysée</span>` : analysed ? html`<span class="badge warn pt-state">nouvelle</span>` : ''}</div>
            <div class="pt-meta faint">${p.width && p.height ? `${p.width}×${p.height}` : ''} · ${(p.bytes / 1024).toFixed(0)} Ko</div>
            <div class="pt-actions">
              <button class="btn ghost icon sm" data-act="left" title="Avancer" ${i === 0 ? raw('disabled') : ''}>${icon('left', 15)}</button>
              <button class="btn ghost icon sm" data-act="right" title="Reculer" ${i === L.pages.length - 1 ? raw('disabled') : ''}>${icon('right', 15)}</button>
              <button class="btn ghost icon sm" data-act="rotate" title="Pivoter de 90°">${icon('refresh', 15)}</button>
              <button class="btn ghost icon sm" data-act="replace" title="Remplacer cette photo">${icon('upload', 15)}</button>
              ${analysed && p.analyzed ? html`<button class="btn ghost icon sm" data-act="reanalyse" title="Réanalyser cette page avec Gemini">${icon('sparkle', 15)}</button>` : ''}
              <button class="btn ghost icon sm" data-act="delete" title="Supprimer">${icon('trash', 15)}</button>
            </div></div>`)}</div>` : ''}
        <input type="file" id="repl" accept="${ACCEPT}" hidden>
        <div class="alert mt" style="font-size:.86rem"><span class="ico">${icon('info', 16)}</span><div>
          Les photos sont préparées sur ce PC (orientation, redimensionnement, compression), puis envoyées <b>une seule fois à Gemini</b> (Google) pour l'analyse.
          Elles restent ensuite uniquement sur cet ordinateur ; le reste du parcours n'utilise que le texte du cours. Évitez de photographier des informations personnelles.</div></div>
        <div id="an-err" class="mt-s"></div>
        <div class="row mt" style="justify-content:flex-end">
          ${analysed && !pending ? html`<button class="btn primary" id="continue">Continuer ${icon('right', 16)}</button>` : ''}
          ${!analysed ? html`<button class="btn primary lg" id="analyse" ${L.pages.length && aiOn() ? '' : raw('disabled')}>${icon('sparkle', 18)} Analyser le cours avec Gemini</button>` : ''}
          ${analysed && pending ? html`<button class="btn primary" id="analyse">${icon('sparkle', 16)} Analyser ${plural(pending, 'nouvelle page', 'nouvelles pages')}</button>` : ''}
        </div>
        ${!aiOn() ? html`<p class="faint" style="text-align:right;font-size:.84rem">L'analyse nécessite une clé Gemini — <a href="#/settings">configurer</a>.</p>` : ''}
      </div>`);
    const input = $('#file', body);
    const drop = $('#drop', body);
    const prog = $('#progress', body);
    const upload = async (files) => {
      files = [...files].sort((a, b) => a.name.localeCompare(b.name, 'fr', { numeric: true }));
      const room = L.limits.max_pages - L.pages.length;
      if (!room) return toast(`${L.limits.max_pages} pages maximum par leçon.`, 'bad');
      if (files.length > room) toast(`Seules les ${room} premières pages seront ajoutées (${L.limits.max_pages} maximum).`, 'bad', 5000);
      let added = 0;
      for (const [i, f] of files.slice(0, room).entries()) {
        mount(prog, html`<div class="loading" style="padding:6px 0"><div class="spinner"></div><span>Préparation de « ${f.name} » (${i + 1}/${Math.min(files.length, room)})…</span></div>`);
        try {
          const img = await prepareImage(f);
          setL(await post(`/lessons/${lid}/pages`, img));
          added += 1;
        } catch (e) { toast(e.message, 'bad', 6000); }
      }
      mount(prog, '');
      if (added) { toast(`${plural(added, 'page ajoutée', 'pages ajoutées')}`, 'good'); draw('import'); }
    };
    input.onchange = () => upload(input.files);
    ['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
    ['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
    drop.addEventListener('drop', (e) => upload(e.dataTransfer.files));
    drop.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
    let replaceId = null;
    $('#repl', body).onchange = async (e) => {
      const f = e.target.files[0];
      if (!f || !replaceId) return;
      try {
        mount(prog, loading('Préparation de la nouvelle photo…'));
        const img = await prepareImage(f);
        setL(await post(`/lessons/${lid}/pages/${replaceId}`, img));
        toast('Photo remplacée', 'good');
        draw('import');
      } catch (err) { mount(prog, ''); toast(err.message, 'bad', 6000); }
    };
    $$('.page-thumb', body).forEach((t) => {
      const pid = +t.dataset.pid;
      $$('[data-act]', t).forEach((b) => (b.onclick = async () => {
        const act = b.dataset.act;
        try {
          if (act === 'left' || act === 'right') {
            const ids = L.pages.map((p) => p.id);
            const i = ids.indexOf(pid);
            const j = act === 'left' ? i - 1 : i + 1;
            [ids[i], ids[j]] = [ids[j], ids[i]];
            setL(await post(`/lessons/${lid}/pages/order`, { ids }));
          } else if (act === 'rotate') {
            await busy(b, async () => {
              const blob = await (await fetch(`/api/lessons/${lid}/pages/${pid}/image`)).blob();
              const img = await prepareImage(blob, 90, L.pages.find((p) => p.id === pid).name || 'page.jpg');
              setL(await post(`/lessons/${lid}/pages/${pid}`, img));
            });
          } else if (act === 'replace') {
            replaceId = pid;
            $('#repl', body).value = '';
            $('#repl', body).click();
            return;
          } else if (act === 'delete') {
            if (!(await confirmDialog('Supprimer cette page ?', 'La photo sera supprimée de la leçon.', { okLabel: 'Supprimer', danger: true }))) return;
            setL(await del(`/lessons/${lid}/pages/${pid}`));
          } else if (act === 'reanalyse') {
            if (!(await confirmDialog('Réanalyser cette page ?', 'Seule cette photo sera renvoyée à Gemini pour mettre à jour le cours détecté. Vos modifications sur les autres pages sont conservées.', { okLabel: 'Réanalyser' }))) return;
            await analyse(pid);
            return;
          }
          draw('import');
        } catch (e) { toast(e.message, 'bad', 6000); }
      }));
    });
    const analyse = async (pageId) => {
      mount(body, html`<div class="card pad-lg center analysing"><div class="spinner big"></div>
        <h2>Gemini lit votre cours…</h2><p class="muted">Lecture des pages, des tableaux et des annotations. Cela peut prendre jusqu'à une minute.</p></div>`);
      $$('.stepper li', el).forEach((li, i) => li.classList.toggle('on', i === 1));
      try {
        setL(await post(`/lessons/${lid}/analyze`, pageId ? { page_id: pageId } : {}));
        toast('Analyse terminée : vérifiez le cours détecté.', 'good');
        draw('review');
      } catch (e) {
        await draw('import');
        mount($('#an-err', el), errorBox(e));
        $('#an-err', el).scrollIntoView({ block: 'center' });
      }
    };
    if ($('#analyse', body)) $('#analyse', body).onclick = () => analyse(null);
    if ($('#continue', body)) $('#continue', body).onclick = () => draw(L.analysis.validated ? (L.plan ? 'path' : 'goal') : 'review');
  }

  // ------------------------------------------------------------ 3. vérifier le cours détecté
  async function reviewView(body) {
    const a = JSON.parse(JSON.stringify(L.analysis));
    const lines = (arr) => (arr || []).join('\n');
    const notionCard = (n, i) => html`<div class="card notion-edit" data-i="${i}">
      <div class="row between nowrap"><input class="input" data-f="name" value="${n.name}" placeholder="Nom de la notion" style="font-weight:650">
        <button class="btn ghost icon sm" data-rm="${i}" title="Retirer cette notion">${icon('trash', 15)}</button></div>
      <div class="row mt-s" style="gap:6px">${(n.source_pages || []).length ? html`<span class="badge">page ${n.source_pages.join(', ')}</span>` : ''}
        ${n.from_handwriting ? html`<span class="badge warn">${icon('verb', 11)} notes manuscrites</span>` : ''}${n.user_added ? html`<span class="badge accent">ajoutée par vous</span>` : ''}</div>
      <div class="field mt-s"><label>Règle (telle que dans votre cours)</label><textarea class="input" rows="3" data-f="rule_fr">${n.rule_fr}</textarea></div>
      <details class="mt-s"><summary class="faint" style="cursor:pointer;font-size:.86rem">Formes, exemples et exceptions (${(n.examples || []).length + (n.exceptions || []).length + (n.forms || []).length})</summary>
        <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(200px,1fr));margin-top:8px">
          <div class="field"><label>Formes / conjugaisons (une par ligne)</label><textarea class="input" rows="3" data-f="forms">${lines(n.forms)}</textarea></div>
          <div class="field"><label>Exemples du cours</label><textarea class="input" rows="3" data-f="examples">${lines(n.examples)}</textarea></div>
          <div class="field"><label>Exceptions</label><textarea class="input" rows="3" data-f="exceptions">${lines(n.exceptions)}</textarea></div>
        </div></details></div>`;
    const expRow = (e, i) => html`<div class="exp-row" data-e="${i}"><span class="badge">${SKILL_LABELS[e.skill] || e.skill}</span>
      <span class="exp-txt">${e.text_fr}${e.evidence_fr ? html`<small class="faint"> — ${e.evidence_fr}</small>` : ''}</span>
      <span class="badge ${(BASIS[e.basis] || BASIS.learner)[1]}">${(BASIS[e.basis] || BASIS.learner)[0]}</span>
      <button class="btn ghost icon sm" data-erm="${i}" title="Retirer">${icon('x', 14)}</button></div>`;
    const drawReview = () => {
      mount(body, html`
        ${a.is_english_lesson === false ? html`<div class="alert warn mb"><span class="ico">${icon('alert', 18)}</span><div><div class="title">Ce document ne semble pas être un cours d'anglais</div>
          <p>${a.summary_fr || ''} Vérifiez les photos ou continuez si vous le souhaitez.</p></div></div>` : ''}
        ${a.unreadable && a.unreadable.length ? html`<div class="alert warn mb"><span class="ico">${icon('eye', 18)}</span><div><div class="title">Parties illisibles — Gemini ne les a pas inventées</div>
          <ul style="margin:4px 0 6px;padding-left:18px">${a.unreadable.map((u) => html`<li><b>Page ${u.page}</b> : ${u.location_fr}${u.impact_fr ? ' — ' + u.impact_fr : ''}</li>`)}</ul>
          <p>Complétez la règle ci-dessous, ou remplacez la photo puis réanalysez la page (étape « Importer »).</p></div></div>` : ''}
        ${(a.pages || []).some((p) => p.orientation_note_fr) ? html`<div class="alert mb" style="font-size:.88rem"><span class="ico">${icon('refresh', 16)}</span><div>${a.pages.filter((p) => p.orientation_note_fr).map((p) => html`<div>Page ${p.page} : ${p.orientation_note_fr}</div>`)}</div></div>` : ''}
        <div class="card pad-lg">
          <h2 style="margin-top:0">${icon('eye', 18)} Vérifiez ce que Gemini a compris</h2>
          <p class="muted" style="margin-top:-4px">Corrigez le titre, précisez une règle ou ajoutez ce qui manque : le parcours sera construit uniquement à partir de ce cours validé.</p>
          <div class="grid" style="grid-template-columns:minmax(0,1fr) minmax(0,1.4fr)">
            <div class="field"><label>Titre de la leçon</label><input class="input" id="r-title" value="${a.title || L.title}"></div>
            <div class="field"><label>Résumé</label><textarea class="input" rows="2" id="r-sum">${a.summary_fr || ''}</textarea></div>
          </div>
          <h3 class="mt">Notions du cours (${a.notions.length})</h3>
          <div class="stack" id="notions">${a.notions.map(notionCard)}</div>
          <button class="btn sm mt-s" id="add-notion">${icon('plus', 14)} Ajouter une notion</button>
          ${a.tables && a.tables.length ? html`<h3 class="mt">Tableaux détectés</h3>${a.tables.map((t) => html`<div class="table-wrap mt-s"><div class="faint" style="font-size:.84rem;font-weight:600">${t.title}</div>
            <table class="table">${t.headers.length ? html`<thead><tr>${t.headers.map((h) => html`<th>${h}</th>`)}</tr></thead>` : ''}<tbody>${t.rows.map((r) => html`<tr>${r.map((c) => html`<td>${c}</td>`)}</tr>`)}</tbody></table></div>`)}` : ''}
          ${(a.teacher_notes || []).length || (a.course_exercises || []).length ? html`<div class="grid mt" style="grid-template-columns:repeat(auto-fit,minmax(240px,1fr))">
            ${(a.teacher_notes || []).length ? html`<div><h3>${icon('verb', 16)} Annotations du professeur</h3><ul class="plain">${a.teacher_notes.map((t) => html`<li>${t}</li>`)}</ul></div>` : ''}
            ${(a.course_exercises || []).length ? html`<div><h3>${icon('list', 16)} Exercices présents dans le cours</h3><ul class="plain">${a.course_exercises.map((t) => html`<li>${t}</li>`)}</ul></div>` : ''}</div>` : ''}
        </div>
        <div class="card pad-lg mt">
          <h2 style="margin-top:0">${icon('target', 18)} Ce qui semble attendu pour l'évaluation</h2>
          ${a.expectations_clarity !== 'clear' ? html`<div class="alert ${a.expectations_clarity === 'unclear' ? 'warn' : 'info'} mb"><span class="ico">${icon('info', 16)}</span><div>
            <div class="title">${a.expectations_clarity === 'unclear' ? 'Attentes peu claires dans le document' : 'Attentes en partie déduites'}</div>
            <p>${a.expectations_note_fr || 'Le document ne précise pas tout ce qui sera évalué.'} Ajoutez les consignes de votre professeur à l'étape suivante.</p></div></div>` : ''}
          <div id="exps">${a.expectations.map(expRow)}</div>
          <div class="row nowrap mt-s"><select class="input" id="e-skill" style="max-width:150px">${Object.entries(SKILL_LABELS).map(([k, v]) => html`<option value="${k}">${v}</option>`)}</select>
            <input class="input" id="e-text" placeholder="Ajouter une attente (ex. : savoir former le génitif des noms au pluriel)">
            <button class="btn" id="e-add">${icon('plus', 15)}</button></div>
        </div>
        ${a.additions && a.additions.length ? html`<div class="card mt"><h3 style="margin-top:0">${icon('sparkle', 16)} Compléments proposés par Gemini <span class="badge warn">absents de votre cours</span></h3>
          <p class="faint" style="font-size:.86rem;margin-top:-4px">Ils ne sont pas utilisés pour les exercices, sauf si vous les ajoutez à vos notions.</p>
          ${a.additions.map((ad, i) => html`<div class="exp-row"><span class="exp-txt">${ad.text_fr}${ad.reason_fr ? html`<small class="faint"> — ${ad.reason_fr}</small>` : ''}</span>
            <button class="btn sm" data-adopt="${i}">${icon('plus', 13)} Ajouter à mes notions</button></div>`)}</div>` : ''}
        <div class="row mt" style="justify-content:flex-end"><div id="rv-err"></div>
          <button class="btn primary lg" id="validate">${icon('check', 18)} Valider le cours</button></div>`);
      $$('[data-rm]', body).forEach((b) => (b.onclick = () => { collect(); a.notions.splice(+b.dataset.rm, 1); drawReview(); }));
      $('#add-notion', body).onclick = () => { collect(); a.notions.push({ id: '', name: '', rule_fr: '', forms: [], examples: [], exceptions: [], user_added: true }); drawReview(); $$('.notion-edit input', body).pop().focus(); };
      $$('[data-erm]', body).forEach((b) => (b.onclick = () => { collect(); a.expectations.splice(+b.dataset.erm, 1); drawReview(); }));
      $('#e-add', body).onclick = () => {
        const t = $('#e-text', body).value.trim();
        if (!t) return;
        collect();
        a.expectations.push({ skill: $('#e-skill', body).value, text_fr: t, basis: 'learner', evidence_fr: '' });
        drawReview();
      };
      $$('[data-adopt]', body).forEach((b) => (b.onclick = () => {
        collect();
        const ad = a.additions.splice(+b.dataset.adopt, 1)[0];
        a.notions.push({ id: '', name: ad.text_fr.slice(0, 80), rule_fr: ad.text_fr, forms: [], examples: [], exceptions: [], user_added: true });
        drawReview();
      }));
      $('#validate', body).onclick = async () => {
        collect();
        try {
          setL(await busy($('#validate', body), () => post(`/lessons/${lid}/review`, {
            title: a.title, summary_fr: a.summary_fr, notions: a.notions, expectations: a.expectations, additions: a.additions || [],
          })));
          toast('Cours validé', 'good');
          draw(L.plan ? 'path' : 'goal');
        } catch (e) { mount($('#rv-err', body), errorBox(e)); }
      };
    };
    const collect = () => {
      a.title = $('#r-title', body).value.trim();
      a.summary_fr = $('#r-sum', body).value.trim();
      $$('.notion-edit', body).forEach((card) => {
        const n = a.notions[+card.dataset.i];
        const v = (f) => $(`[data-f=${f}]`, card).value;
        n.name = v('name').trim();
        n.rule_fr = v('rule_fr').trim();
        ['forms', 'examples', 'exceptions'].forEach((f) => { n[f] = v(f).split('\n').map((s) => s.trim()).filter(Boolean); });
      });
    };
    drawReview();
  }

  // ------------------------------------------------------------ 4. objectif
  async function goalView(body) {
    const g = L.goal || { level: app.state.settings.level || 'B1', preset: '', objective: '' };
    mount(body, html`<div class="card pad-lg">
      <h2 style="margin-top:0">${icon('target', 18)} Votre objectif pour « ${L.title} »</h2>
      <div class="label-sm">Niveau de langue des exercices (CECRL)</div>
      <div class="level-cards mt-s" id="lvls">${LEVELS.map((l) => html`<button class="level-card ${l === g.level ? 'on' : ''}" data-l="${l}"><b>${l}</b><span>${LEVEL_NAMES[l]}</span></button>`)}</div>
      <div class="alert info mt-s" style="font-size:.88rem"><span class="ico">${icon('info', 16)}</span><div>
        Le niveau règle la <b>langue des exercices</b> : vocabulaire, longueur et complexité des phrases, situations et tournures.
        <b>Les règles de votre cours restent toujours exigées</b>, quel que soit le niveau : une forme fausse est comptée fausse, même en A1.</div></div>
      <div class="label-sm mt">Ce que vous voulez atteindre</div>
      <div class="chips mt-s" id="presets">${Object.entries(L.presets).map(([k, v]) => html`<button class="chip ${g.preset === k ? 'on' : ''}" data-p="${k}">${v.replace(/^Je veux /, '').replace(/\.$/, '')}</button>`)}</div>
      <textarea class="input mt-s" id="objective" rows="2" placeholder="Précisez avec vos mots (ex. : « Je veux être capable de faire l'exercice 3 du cours sans aide »)">${g.objective || ''}</textarea>
      <h3 class="mt">${icon('user', 16)} Les attentes de votre professeur <span class="faint" style="font-weight:400;font-size:.85rem">(facultatif, mais très utile)</span></h3>
      <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(230px,1fr))">
        <div class="field"><label>Consignes données à l'oral</label><textarea class="input" rows="3" id="t-oral" placeholder="Ex. : « Bien apprendre les exceptions »">${g.teacher_oral || ''}</textarea></div>
        <div class="field"><label>Annoncé pour le prochain contrôle</label><textarea class="input" rows="3" id="t-scope" placeholder="Ex. : « Exercices du type 2 et 3, traduction de phrases »">${g.test_scope || ''}</textarea></div>
        <div class="field"><label>Points sur lesquels il a insisté</label><textarea class="input" rows="3" id="t-emph" placeholder="Ex. : « Ne pas oublier l'apostrophe après le s du pluriel »">${g.teacher_emphasis || ''}</textarea></div>
      </div>
      <div class="row mt nowrap" style="align-items:flex-end">
        <div class="field" style="max-width:260px"><label>Temps que vous voulez y consacrer</label>
          <select class="input" id="minutes"><option value="">Pas de préférence</option>${[20, 30, 45, 60, 90, 120, 180].map((m) => html`<option value="${m}" ${g.minutes === m ? raw('selected') : ''}>${m < 60 ? m + ' min' : (m / 60) + ' h' + (m % 60 ? ' 30' : '')}</option>`)}</select></div>
        <div style="flex:1"></div>
        <div id="g-err"></div>
        <button class="btn primary lg" id="make" ${aiOn() ? '' : raw('disabled')}>${icon('wand', 18)} ${L.plan ? 'Recréer mon parcours' : 'Créer mon parcours'}</button>
      </div>
      ${L.plan ? html`<p class="faint" style="text-align:right;font-size:.84rem">Recréer le parcours remet votre progression de cette leçon à zéro (vos réponses passées restent dans les statistiques).</p>` : ''}
    </div>`);
    let level = g.level, preset = g.preset;
    $$('#lvls .level-card', body).forEach((b) => (b.onclick = () => { level = b.dataset.l; $$('#lvls .level-card', body).forEach((x) => x.classList.toggle('on', x === b)); }));
    $$('#presets .chip', body).forEach((c) => (c.onclick = () => {
      preset = preset === c.dataset.p ? '' : c.dataset.p;
      $$('#presets .chip', body).forEach((x) => x.classList.toggle('on', x.dataset.p === preset));
      if (preset) $('#objective', body).value = L.presets[preset];
    }));
    $('#make', body).onclick = async () => {
      if (L.plan && !(await confirmDialog('Recréer le parcours ?', 'Votre progression actuelle sur cette leçon sera remise à zéro.', { okLabel: 'Recréer' }))) return;
      const payload = { level, preset, objective: $('#objective', body).value.trim(), teacher_oral: $('#t-oral', body).value.trim(),
        test_scope: $('#t-scope', body).value.trim(), teacher_emphasis: $('#t-emph', body).value.trim(), minutes: $('#minutes', body).value };
      try {
        await post(`/lessons/${lid}/goal`, payload);
        mount(body, html`<div class="card pad-lg center analysing"><div class="spinner big"></div><h2>Gemini construit votre parcours…</h2>
          <p class="muted">Étapes progressives à partir de votre cours, de votre objectif et des attentes du professeur.</p></div>`);
        setL(await post(`/lessons/${lid}/plan`, {}));
        draw('path');
      } catch (e) { await draw('goal'); mount($('#g-err', el), errorBox(e)); $('#g-err', el).scrollIntoView({ block: 'center' }); }
    };
  }

  // ------------------------------------------------------------ 5. parcours
  async function pathView(body) {
    const P = L.plan;
    if (!P) return goalView(body);
    const cur = L.current_step;
    const ns = Object.values(L.notion_stats || {});
    const dots = (d) => html`<span class="badge" title="Difficulté ${d}/3">${'●'.repeat(d)}${'○'.repeat(3 - d)}</span>`;
    mount(body, html`
      ${(P.warnings_fr || []).map((w) => html`<div class="alert warn mb"><span class="ico">${icon('alert', 16)}</span><div>${w}</div></div>`)}
      <div class="grid" style="grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);align-items:start" id="pgrid">
        <div class="card pad-lg">
          <div class="tag">Objectif</div><p style="margin:4px 0 16px;font-weight:550">${P.objective_fr}</p>
          <ol class="step-list">${P.steps.map((s, i) => {
            const state = s.status === 'done' ? 'done' : i === cur || (s.status === 'in_progress') ? 'current' : 'todo';
            const locked = P.steps.slice(0, i).some((x) => x.status !== 'done');
            return html`<li class="${state} ${s.final ? 'final' : ''} ${s.remedial ? 'remedial' : ''}">
              <span class="sl-num">${s.status === 'done' ? icon('check', 14) : s.final ? icon('trophy', 14) : i + 1}</span>
              <div class="sl-body"><div class="row between nowrap"><b>${s.title_fr}</b>
                ${s.status === 'done' && s.score != null ? html`<span class="badge ${s.score >= 0.8 ? 'good' : s.score >= 0.6 ? 'warn' : 'bad'}">${pct(s.score)}</span>` : ''}</div>
                <div class="muted" style="font-size:.88rem">${s.aim_fr}</div>
                <div class="row mt-s" style="gap:5px">${s.remedial ? html`<span class="badge warn">Remédiation</span>` : ''}${dots(s.difficulty)}
                  ${s.final ? html`<span class="badge">${s.count} exercices · tous formats</span>` : s.formats.map((f) => html`<span class="badge">${FORMAT_LABELS[f] || f}</span>`)}</div>
                <div class="row mt-s">${!locked && s.status !== 'done' ? html`<button class="btn primary sm" data-run="${i}">${icon('play', 14)} ${s.n_items ? 'Continuer' : 'Commencer'}</button>` : ''}
                  ${s.status === 'done' && !s.final ? html`<button class="btn sm" data-redo="${i}">${icon('redo', 14)} Refaire (nouveaux exercices)</button>` : ''}
                  ${s.status === 'done' && s.final ? html`<button class="btn sm" data-result>${icon('trophy', 14)} Voir le bilan</button>` : ''}
                  ${locked ? html`<span class="faint" style="font-size:.82rem">Après l'étape précédente</span>` : ''}</div></div></li>`;
          })}</ol>
          <div id="run-err" class="mt-s"></div>
        </div>
        <div class="stack">
          <div class="card"><h3 style="margin-top:0">${icon('chart', 16)} Maîtrise par notion</h3>
            ${ns.map((n) => html`<div class="notion-bar"><div class="row between nowrap" style="font-size:.88rem"><span>${n.name}</span><span class="faint">${n.n ? pct(n.mastery) : '—'}</span></div>
              <div class="bar thin ${n.mastery >= 0.8 ? 'good' : ''}"><span style="width:${(n.mastery || 0) * 100}%"></span></div></div>`)}
            <p class="faint" style="font-size:.8rem;margin-bottom:0">Calculée sur vos réponses (les plus récentes comptent davantage).</p></div>
          <div class="card"><h3 style="margin-top:0">${icon('settings', 16)} Options</h3>
            <div class="stack" style="gap:8px">
              <button class="btn sm" id="edit-goal">${icon('target', 14)} Modifier l'objectif</button>
              <button class="btn sm" id="edit-course">${icon('eye', 14)} Revoir le cours détecté</button>
              <button class="btn sm danger" id="restart">${icon('refresh', 14)} Recommencer le parcours</button></div></div>
        </div></div>`);
    if (window.innerWidth < 900) $('#pgrid', body).style.gridTemplateColumns = '1fr';
    $$('[data-run]', body).forEach((b) => (b.onclick = () => runStep(+b.dataset.run, false, b)));
    $$('[data-redo]', body).forEach((b) => (b.onclick = () => runStep(+b.dataset.redo, true, b)));
    if ($('[data-result]', body)) $('[data-result]', body).onclick = () => draw('result');
    $('#edit-goal', body).onclick = () => draw('goal');
    $('#edit-course', body).onclick = () => draw('review');
    $('#restart', body).onclick = async () => {
      if (!(await confirmDialog('Recommencer le parcours ?', 'Les étapes repartent de zéro avec de nouveaux exercices. Le cours et l\'objectif sont conservés.', { okLabel: 'Recommencer', danger: true }))) return;
      setL(await post(`/lessons/${lid}/restart`, {}));
      draw('path');
    };
  }

  // ------------------------------------------------------------ 6. exercices d'une étape
  async function runStep(idx, regenerate, btn) {
    let d;
    try {
      const go = () => post(`/lessons/${lid}/steps/${idx}/start`, { regenerate });
      if (btn) {
        const needGen = regenerate || !L.plan.steps[idx].n_items;
        d = await busy(btn, go, needGen ? 'Gemini prépare les exercices…' : 'Chargement…');
      } else d = await go();
    } catch (e) {
      const zone = $('#run-err', el);
      if (zone) { mount(zone, errorBox(e)); return; }
      mount($('#lbody', el), html`<div class="card">${errorBox(e)}<button class="btn mt" id="bk">${icon('left', 15)} Mon parcours</button></div>`);
      $('#bk', el).onclick = () => reload('path');
      return;
    }
    view = 'run';
    const s = d.step;
    const body = $('#lbody', el);
    $$('.stepper li', el).forEach((li, i) => { li.classList.toggle('on', i === 5); });
    const todo = d.items.filter((it) => !it.answered);
    const start = () => {
      if (!todo.length) return finishStep(idx);
      cleanup = runExercises(body, todo, { title: s.title_fr, sessionKind: 'lesson', checkPath: `/lessons/${lid}/check`,
        quitExits: true, onExit: () => reload('path'), onComplete: () => finishStep(idx) });
    };
    mount(body, html`<div class="ex-wrap"><div class="card pad-lg">
      <div class="row between nowrap"><div class="tag">${s.final ? 'Évaluation finale' : `Étape ${idx + 1} sur ${L.plan.steps.length}`}</div>
        ${s.remedial ? html`<span class="badge warn">Remédiation</span>` : ''}</div>
      <h2 style="margin:6px 0">${s.title_fr}</h2>
      ${s.intro_fr ? html`<p class="lead">${s.intro_fr}</p>` : ''}
      ${s.final ? html`<div class="alert info"><span class="ico">${icon('trophy', 18)}</span><div>
        <p><b>${plural(d.items.length, 'exercice')}</b> couvrant toutes les notions du cours, de difficulté croissante, sans aide. Prenez votre temps : chaque réponse est corrigée en détail.</p>
        ${d.coverage && d.coverage.missing.length ? html`<p class="mt-s"><b>Attention :</b> le test généré ne couvre pas ${d.coverage.missing.join(', ')}. Le critère « toutes les notions évaluées » ne pourra pas être validé ; vous pourrez générer une nouvelle évaluation.</p>` : ''}</div></div>` : ''}
      ${d.notions.length ? html`<div class="stack mt" style="gap:10px">${d.notions.map((n) => html`<div class="rule-card">
        <b>${n.name}</b><div>${n.rule_fr}</div>
        ${n.forms && n.forms.length ? html`<div class="faint mt-s" style="font-size:.86rem">${n.forms.join(' · ')}</div>` : ''}
        ${n.examples && n.examples.length ? html`<ul>${n.examples.slice(0, 4).map((x) => html`<li><i>${x}</i></li>`)}</ul>` : ''}
        ${n.exceptions && n.exceptions.length ? html`<div style="font-size:.88rem"><span class="badge warn">Exceptions</span> ${n.exceptions.join(' · ')}</div>` : ''}</div>`)}</div>` : ''}
      <div class="row mt" style="justify-content:space-between"><button class="btn ghost" id="back">${icon('left', 15)} Parcours</button>
        <button class="btn primary lg" id="go">${todo.length < d.items.length && todo.length ? `Reprendre (${todo.length} restants)` : todo.length ? `Commencer les ${d.items.length} exercices` : 'Voir le résultat'} ${icon('right', 16)}</button></div>
    </div></div>`);
    $('#back', body).onclick = () => reload('path');
    $('#go', body).onclick = start;
  }

  async function finishStep(idx) {
    const body = $('#lbody', el);
    mount(body, loading('Calcul de vos résultats…'));
    let r;
    try { r = await post(`/lessons/${lid}/steps/${idx}/finish`, {}); } catch (e) { mount(body, errorBox(e)); return; }
    setL(r.lesson);
    if (r.result) { draw('result'); return; }
    const s = L.plan.steps[idx];
    const next = L.plan.steps.findIndex((x, i) => i > idx && x.status !== 'done');
    const notions = L.notion_stats || {};
    mount(body, html`<div class="ex-wrap"><div class="card pad-lg center">
      <div class="tag">Étape terminée</div><h2 style="margin:6px 0">${s.title_fr}</h2>
      <div class="score-big" style="margin:12px 0;color:${s.score >= 0.8 ? 'var(--good)' : s.score >= 0.6 ? 'var(--warn)' : 'var(--bad)'}">${pct(s.score)}</div>
      <div style="text-align:left;max-width:460px;margin:0 auto">${Object.entries(s.per_notion || {}).map(([k, v]) => html`<div class="notion-bar">
        <div class="row between nowrap" style="font-size:.88rem"><span>${(notions[k] || {}).name || k}</span><span class="faint">${pct(v)}</span></div>
        <div class="bar thin ${v >= 0.8 ? 'good' : ''}"><span style="width:${v * 100}%"></span></div></div>`)}</div>
      ${r.messages.map((m) => html`<div class="alert ${/consolider|fragile/.test(m) ? 'warn' : 'good'} mt" style="text-align:left"><span class="ico">${icon(/consolider|fragile/.test(m) ? 'redo' : 'zap', 16)}</span><div>${m}</div></div>`)}
      <div class="row mt" style="justify-content:center">
        <button class="btn" id="to-path">${icon('path', 15)} Mon parcours</button>
        ${next >= 0 ? html`<button class="btn primary" id="next">${L.plan.steps[next].final ? 'Passer l\'évaluation finale' : 'Étape suivante'} ${icon('right', 15)}</button>` : ''}</div>
    </div></div>`);
    $('#to-path', body).onclick = () => draw('path');
    if ($('#next', body)) $('#next', body).onclick = (e) => runStep(next, false, e.currentTarget);
  }

  // ------------------------------------------------------------ 7. bilan
  async function resultView(body) {
    const R = L.result;
    if (!R) return pathView(body);
    const cls = R.achieved ? 'good' : R.verdict === "Proche de l'objectif" ? 'warn' : 'bad';
    mount(body, html`
      <div class="card pad-lg result-hero ${cls}">
        <div><div class="tag">Évaluation finale${R.round > 1 ? ` · tentative ${R.round}` : ''}</div>
          <h2 style="margin:4px 0">${R.verdict}</h2>
          <div class="row" style="gap:10px;margin-top:8px"><span class="muted">Niveau visé</span><span class="badge accent lvl">${R.target}</span>
            ${icon('right', 15)}<span class="muted">Niveau estimé sur cette leçon</span><span class="badge ${R.estimated ? (R.achieved ? 'good' : 'warn') : 'bad'} lvl">${R.estimated || 'inférieur à ' + (LEVELS[LEVELS.indexOf(R.target) - 1] || R.target)}</span></div></div>
        <div class="center"><div class="score-big">${pct(R.weighted)}</div><div class="faint" style="font-size:.82rem">score pondéré · ${pct(R.raw)} de bonnes réponses</div></div>
      </div>
      <div class="grid mt" style="grid-template-columns:repeat(auto-fit,minmax(300px,1fr));align-items:start">
        <div class="card"><h3 style="margin-top:0">${icon('list', 16)} Critères de validation</h3>
          ${R.criteria.map((c) => html`<div class="crit ${c.ok ? 'ok' : 'ko'}"><span class="ci">${icon(c.ok ? 'check' : 'x', 15)}</span>
            <div><div>${c.label}</div><div class="faint" style="font-size:.82rem">${c.value == null ? '' : c.pct ? `${pct(c.value)} (seuil ${pct(c.threshold)})` : c.id === 'coverage' ? '' : `${c.value} (minimum ${c.threshold})`}${c.detail ? ' — ' + c.detail : ''}</div></div></div>`)}
          <p class="faint" style="font-size:.8rem;margin-bottom:0">${R.method_fr}</p></div>
        <div class="card"><h3 style="margin-top:0">${icon('chart', 16)} Notions</h3>
          ${R.per_notion.map((n) => html`<div class="notion-bar"><div class="row between nowrap" style="font-size:.88rem"><span>${n.name}</span>
            <span class="badge ${n.score >= 0.75 ? 'good' : n.score >= 0.5 ? 'warn' : 'bad'}">${n.score >= 0.75 ? 'maîtrisée' : n.score >= 0.5 ? 'fragile' : 'non acquise'} · ${pct(n.score)}</span></div>
            <div class="bar thin ${n.score >= 0.75 ? 'good' : ''}"><span style="width:${n.score * 100}%"></span></div></div>`)}
          ${R.recurring.length ? html`<h3>${icon('redo', 16)} Erreurs récurrentes</h3>${R.recurring.map((g) => html`<div class="corr">
            <div><b>${g.notion}</b> · ${g.type} <span class="badge">${g.count}×</span></div>
            ${g.examples.map((x) => html`<div class="fix" style="font-size:.88rem"><del>${x.answer}</del> → <ins>${x.expected}</ins></div>`)}</div>`)}` : ''}</div>
      </div>
      ${R.history.length > 1 ? html`<div class="card mt"><h3 style="margin-top:0">Historique des évaluations</h3><div class="row">${R.history.map((h) => html`<span class="badge ${h.achieved ? 'good' : ''}">Tentative ${h.round} : ${pct(h.weighted)}</span>`)}</div></div>` : ''}
      <div class="row mt" style="justify-content:flex-end">
        <a class="btn" href="#/lessons">${icon('left', 15)} Mes cours</a>
        <button class="btn" id="restart">${icon('refresh', 15)} Recommencer tout le parcours</button>
        ${!R.achieved ? html`<button class="btn primary" id="revise">${icon('target', 15)} Parcours de révision ciblé</button>` : ''}</div>`);
    $('#restart', body).onclick = async () => {
      if (!(await confirmDialog('Recommencer le parcours ?', 'Les étapes repartent de zéro avec de nouveaux exercices.', { okLabel: 'Recommencer' }))) return;
      setL(await post(`/lessons/${lid}/restart`, {}));
      draw('path');
    };
    if ($('#revise', body)) $('#revise', body).onclick = async () => {
      setL(await post(`/lessons/${lid}/revision`, {}));
      toast('Parcours de révision ajouté : notions fragiles, puis nouvelle évaluation.', 'good', 4500);
      draw('path');
    };
  }

  await draw();
  return () => { if (typeof cleanup === 'function') cleanup(); };
}
