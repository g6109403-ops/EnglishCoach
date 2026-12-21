// Vocabulaire : découverte de mots, cartes mémoire à répétition espacée, liste personnelle, verbes irréguliers.
import { del, get, post } from '../api.js';
import { app, refreshChrome } from '../app.js';
import { $, $$, busy, confirmDialog, errorBox, html, icon, levelBadge, loading, modal, mount, plural, raw, toast } from '../ui.js';
import { norm, speak, ttsSupported } from '../speech.js';
import { runExercises } from './runner.js';

const CAT_ICONS = { home: 'home', plane: 'plane', flask: 'flask', laptop: 'laptop', ball: 'ball', briefcase: 'briefcase', chat: 'chat', cap: 'cap', verb: 'verb', star: 'star' };

export async function render(el, params) {
  const [a, b] = params;
  if (a === 'review') return review(el);
  if (a === 'deck') return deckPage(el);
  if (a === 'irregular') return irregular(el);
  if (a === 'discover' || a === 'cat') return category(el, b, a);
  await home(el);
  if (a === 'add') addWordModal(() => home(el));
}

const sayBtn = (text, size = 16) => ttsSupported && text ? html`<button class="btn ghost icon sm" data-say="${text}" title="Écouter">${icon('volume', size)}</button>` : '';
function bindSay(root) { $$('[data-say]', root).forEach((b) => (b.onclick = (e) => { e.stopPropagation(); speak(b.dataset.say); })); }

async function home(el) {
  mount(el, loading());
  const d = await get('/vocab/categories');
  const learned = d.categories.reduce((a, c) => a + c.learned, 0);
  mount(el, html`
    <div class="page-head"><div><h1>Vocabulaire</h1><p>Apprenez de nouveaux mots puis ancrez-les avec la répétition espacée.</p></div>
      <div class="row"><a class="btn" href="#/vocab/deck">${icon('list', 16)} Mes cartes</a><button class="btn" id="add">${icon('plus', 16)} Ajouter un mot</button></div></div>
    <div class="grid g3 mb">
      <div class="card tile"><div class="label">${icon('cards', 15)} À réviser maintenant</div><div class="value">${d.due}</div>
        <a class="btn ${d.due ? 'primary' : ''} sm mt-s" href="#/vocab/review">${d.due ? 'Réviser' : 'Rien à réviser'}</a></div>
      <div class="card tile"><div class="label">${icon('star', 15)} Cartes dans mon paquet</div><div class="value">${d.total_cards}</div><div class="sub">mots et expressions</div></div>
      <div class="card tile"><div class="label">${icon('trophy', 15)} Mots retenus</div><div class="value">${learned}</div><div class="sub">intervalle de révision ≥ 4 jours</div></div>
    </div>
    <div class="row between"><h2 style="margin:0">Catégories</h2><a class="btn sm" href="#/vocab/irregular">${icon('verb', 15)} Quiz verbes irréguliers</a></div>
    <div class="auto-grid mt">${d.categories.map((c) => html`
      <a class="card clickable" style="color:inherit;text-decoration:none" href="#/vocab/${c.id === 'custom' || c.id === 'irregular_verbs' ? 'cat' : 'discover'}/${c.id}">
        <div class="row nowrap"><div class="ico-tile">${icon(CAT_ICONS[c.icon] || 'star', 19)}</div>
          <div style="min-width:0"><b>${c.label}</b><div class="faint" style="font-size:.82rem">${c.id === 'custom' ? plural(c.in_deck, 'mot') : `${c.in_deck}/${c.bank} dans mon paquet`}</div></div></div>
        <div class="mt">${raw(`<div class="bar thin good"><span style="width:${c.bank ? Math.round((c.learned / c.bank) * 100) : (c.in_deck ? Math.round((c.learned / c.in_deck) * 100) : 0)}%"></span></div>`)}</div>
        <div class="faint mt-s" style="font-size:.78rem">${plural(c.learned, 'mot retenu', 'mots retenus')}</div>
      </a>`)}</div>`);
  $('#add', el).onclick = () => addWordModal(() => home(el));
}

// ---------------------------------------------------------------- découverte / catégorie
async function category(el, cat, mode) {
  mount(el, loading());
  const aiOn = app.state.ai.configured;
  if (mode === 'discover') {
    const d = await get(`/vocab/discover/${cat}?count=5`);
    const draw = (words, remaining, aiWords = []) => {
      const all = [...words, ...aiWords];
      mount(el, html`
        <div class="crumbs"><a href="#/vocab">Vocabulaire</a> › ${d.label}</div>
        <div class="page-head"><div><h1>${d.label}</h1><p>Découvrez ces mots, écoutez-les, puis ajoutez-les à vos cartes de révision.</p></div>
          <div class="row"><a class="btn" href="#/vocab/cat/${cat}">${icon('list', 16)} Tous les mots</a>
          ${all.some((w) => !w.in_deck) ? html`<button class="btn primary" id="addall">${icon('plus', 16)} Tout ajouter</button>` : ''}</div></div>
        ${all.length ? html`<div class="auto-grid" style="grid-template-columns:repeat(auto-fill,minmax(300px,1fr))">${all.map((w, i) => wordCard(w, i))}</div>`
          : html`<div class="card empty"><div class="ico-big">${icon('trophy', 26)}</div>Vous avez déjà ajouté tous les mots intégrés de cette catégorie.</div>`}
        <div class="row mt">
          ${remaining > words.length ? html`<button class="btn" id="more">${icon('refresh', 16)} Autres mots</button>` : ''}
          <button class="btn" id="ai" ${aiOn ? '' : 'disabled'}>${icon('sparkle', 16)} Nouveaux mots avec l'IA</button>
          ${aiOn ? '' : html`<span class="faint" style="font-size:.84rem">Clé Gemini requise pour aller au-delà de la liste intégrée.</span>`}
        </div><div id="err" class="mt"></div>`);
      bindSay(el);
      bindAdd(el, all);
      const more = $('#more', el);
      if (more) more.onclick = () => category(el, cat, mode);
      $('#ai', el).onclick = async (e) => {
        try {
          const r = await busy(e.currentTarget, () => post('/vocab/ai-words', { category: cat, count: 6 }), 'Gemini cherche des mots…');
          draw(words, remaining, [...aiWords, ...r.words]);
        } catch (err) { mount($('#err', el), errorBox(err)); }
      };
      const addall = $('#addall', el);
      if (addall) addall.onclick = async () => {
        for (const w of all.filter((x) => !x.in_deck)) await addWord(w);
        toast('Mots ajoutés à vos cartes', 'good');
        refreshChrome();
        draw(words.map((w) => ({ ...w, in_deck: true })), remaining, aiWords.map((w) => ({ ...w, in_deck: true })));
      };
    };
    draw(d.words, d.remaining);
    return;
  }
  const d = await get('/vocab/category/' + cat);
  const isCustom = cat === 'custom';
  mount(el, html`
    <div class="crumbs"><a href="#/vocab">Vocabulaire</a> › ${d.label}</div>
    <div class="page-head"><div><h1>${d.label}</h1><p>${plural(d.words.length, 'mot')}</p></div>
      <div class="row">${isCustom ? html`<button class="btn primary" id="add">${icon('plus', 16)} Ajouter un mot</button>` : ''}
      ${cat === 'irregular_verbs' ? html`<a class="btn primary" href="#/vocab/irregular">${icon('play', 16)} Quiz</a>` : ''}</div></div>
    <div class="card"><div class="table-wrap"><table class="table"><thead><tr><th></th><th>Anglais</th><th>Français</th><th>Exemple</th><th></th></tr></thead><tbody>
    ${d.words.length ? d.words.map((w, i) => html`<tr><td>${sayBtn(w.word.replace(/ – /g, ', '), 15)}</td>
      <td><b>${w.word}</b>${w.ipa ? html`<div class="faint" style="font-family:var(--mono);font-size:.8rem">${w.ipa}</div>` : ''}</td>
      <td>${w.translation}</td><td class="muted" style="font-size:.86rem">${w.example}</td>
      <td>${isCustom ? html`<button class="btn ghost icon sm" data-del="${w.id}" title="Supprimer">${icon('trash', 15)}</button>`
        : w.in_deck ? html`<span class="badge good">${icon('check', 12)} Ajouté</span>` : html`<button class="btn sm" data-add="${i}">${icon('plus', 14)}</button>`}</td></tr>`)
      : html`<tr><td colspan="5" class="empty">Votre liste est vide. Ajoutez les mots que vous rencontrez !</td></tr>`}
    </tbody></table></div></div>`);
  bindSay(el);
  bindAdd(el, d.words);
  const add = $('#add', el);
  if (add) add.onclick = () => addWordModal(() => category(el, cat, mode), { category: 'custom' });
  $$('[data-del]', el).forEach((b) => (b.onclick = async () => {
    if (!(await confirmDialog('Supprimer ce mot ?', 'Son historique de révision sera aussi supprimé.', { okLabel: 'Supprimer', danger: true }))) return;
    await del('/vocab/cards/' + b.dataset.del);
    category(el, cat, mode);
  }));
}

function wordCard(w, i) {
  return html`<div class="card word-card">
    <div class="row between nowrap"><div style="min-width:0"><div class="w">${w.word}</div><div class="ipa">${w.ipa || ''} ${w.pos ? '· ' + w.pos : ''}</div></div>
      <div class="row nowrap">${sayBtn(w.word)}${w.level ? levelBadge(w.level) : ''}</div></div>
    <div class="tr">${w.translation}</div>
    ${w.example ? html`<div class="ex">${w.example} ${sayBtn(w.example, 14)}</div>` : ''}
    ${w.example_fr ? html`<div class="faint" style="font-size:.84rem">${w.example_fr}</div>` : ''}
    ${(w.synonyms || []).length ? html`<div class="syn">Synonymes : ${w.synonyms.join(', ')}</div>` : ''}
    ${(w.collocations || []).length ? html`<div class="syn">Expressions : ${w.collocations.join(' · ')}</div>` : ''}
    <div class="mt-s">${w.in_deck ? html`<span class="badge good">${icon('check', 12)} Dans mes cartes</span>` : html`<button class="btn sm" data-add="${i}">${icon('plus', 14)} Ajouter à mes cartes</button>`}</div>
  </div>`;
}

async function addWord(w) {
  const body = w.bank_id ? { bank_id: w.bank_id } : { word: w.word, translation: w.translation, ipa: w.ipa, pos: w.pos, example: w.example, example_fr: w.example_fr, synonyms: w.synonyms, collocations: w.collocations, level: w.level, category: w.category || 'custom', source: 'ai' };
  const r = await post('/vocab/cards', body);
  w.in_deck = true;
  return r;
}
function bindAdd(root, list) {
  $$('[data-add]', root).forEach((b) => (b.onclick = async () => {
    try {
      const w = list[+b.dataset.add];
      const r = await addWord(w);
      b.outerHTML = `<span class="badge good">${icon('check', 12).s} ${r.existing ? 'Déjà présent' : 'Ajouté'}</span>`;
      refreshChrome();
    } catch (e) { toast(e.message, 'bad'); }
  }));
}

// ---------------------------------------------------------------- ajout manuel
export function addWordModal(after, preset = {}) {
  const aiOn = app.state.ai.configured;
  let extra = {};
  const m = modal(html`
    <div class="modal-head"><h2>Ajouter un mot</h2><button class="btn ghost icon" data-close>${icon('x', 18)}</button></div>
    <div class="stack">
      <div class="field"><label>Mot ou expression en anglais</label><input class="input" id="w" value="${preset.word || ''}" placeholder="ex. to look forward to"></div>
      <div class="field"><label>Traduction</label><input class="input" id="t" value="${preset.translation || ''}" placeholder="ex. avoir hâte de"></div>
      <div class="field"><label>Exemple (facultatif)</label><input class="input" id="e" value="${preset.example || ''}"></div>
      <div id="extra" class="muted" style="font-size:.88rem"></div>
      <div id="err"></div>
      <div class="row between">
        <button class="btn" id="enrich" ${aiOn ? '' : 'disabled'} title="${aiOn ? '' : 'Clé Gemini requise'}">${icon('sparkle', 15)} Compléter avec l'IA</button>
        <div class="row"><button class="btn" data-close>Annuler</button><button class="btn primary" id="save">Enregistrer</button></div>
      </div>
    </div>`);
  const $m = (s) => m.el.querySelector(s);
  $m('#enrich').onclick = async (e) => {
    const word = $m('#w').value.trim();
    if (!word) return toast("Écrivez d'abord le mot.");
    try {
      const r = await busy(e.currentTarget, () => post('/vocab/enrich', { word, translation: $m('#t').value }), 'Recherche…');
      const w = r.word;
      extra = w;
      $m('#w').value = w.word || word;
      if (!$m('#t').value) $m('#t').value = w.translation || '';
      if (!$m('#e').value) $m('#e').value = w.example || '';
      mount($m('#extra'), html`<div class="card" style="padding:12px"><b>${w.word}</b> <span style="font-family:var(--mono)">${w.ipa}</span> · ${w.pos} ${w.level ? levelBadge(w.level) : ''}
        ${w.example_fr ? html`<div>${w.example_fr}</div>` : ''}${(w.synonyms || []).length ? html`<div>Synonymes : ${w.synonyms.join(', ')}</div>` : ''}</div>`);
    } catch (err) { mount($m('#err'), errorBox(err)); }
  };
  $m('#save').onclick = async () => {
    try {
      const r = await post('/vocab/cards', { ...extra, word: $m('#w').value, translation: $m('#t').value, example: $m('#e').value, category: preset.category || 'custom', source: 'custom' });
      toast(r.existing ? 'Ce mot est déjà dans vos cartes.' : 'Mot ajouté à vos cartes', r.existing ? '' : 'good');
      m.close();
      refreshChrome();
      after && after();
    } catch (e) { mount($m('#err'), errorBox(e)); }
  };
}

// ---------------------------------------------------------------- révision (répétition espacée)
async function review(el) {
  mount(el, loading());
  const d = await get('/vocab/due?limit=40');
  if (!d.cards.length) {
    mount(el, html`<div class="crumbs"><a href="#/vocab">Vocabulaire</a> › Révision</div>
      <div class="card empty"><div class="ico-big">${icon('check', 26)}</div><h2>Aucune carte à réviser</h2>
      <p>Les mots reviendront automatiquement au bon moment. Ajoutez-en de nouveaux pour continuer à progresser.</p>
      <div class="row" style="justify-content:center"><a class="btn primary" href="#/vocab">Découvrir des mots</a></div></div>`);
    return;
  }
  let mode = localStorage.getItem('review-mode') || 'recognize';
  let session = null;
  try { session = (await post('/session/start', { kind: 'vocab', title: 'Révision des cartes' })).id; } catch { /* */ }
  const queue = d.cards.slice();
  let done = 0, good = 0;
  let keyH = null;
  const LABELS = ['À revoir', 'Difficile', 'Bien', 'Facile'];

  const show = () => {
    document.removeEventListener('keydown', keyH);
    if (!queue.length) {
      mount(el, html`<div class="ex-wrap"><div class="card pad-lg center"><div class="tag">Révision terminée</div>
        <div class="score-big" style="margin:12px 0">${good}/${done}</div><p class="muted">cartes réussies du premier coup ou après rappel.</p>
        <div class="row" style="justify-content:center"><a class="btn" href="#/vocab">Retour</a><button class="btn primary" id="again">Vérifier s'il en reste</button></div></div></div>`);
      $('#again', el).onclick = () => review(el);
      refreshChrome();
      return;
    }
    const c = queue[0];
    const production = mode === 'produce';
    mount(el, html`<div class="ex-wrap">
      <div class="ex-top"><a class="btn ghost icon sm" href="#/vocab" title="Quitter">${icon('x', 18)}</a>
        <div class="bar"><span style="width:${(done / (done + queue.length)) * 100}%"></span></div>
        <span class="muted" style="font-size:.85rem;font-weight:600">${queue.length} restante(s)</span></div>
      <div class="row between mb"><div class="seg"><button class="${!production ? 'on' : ''}" data-m="recognize">Anglais → français</button><button class="${production ? 'on' : ''}" data-m="produce">Français → anglais</button></div>
        <span class="faint" style="font-size:.8rem">${raw('<kbd>Espace</kbd> retourner · <kbd>1</kbd>–<kbd>4</kbd> noter')}</span></div>
      <div class="flash-stage"><div class="flashcard" id="fc">
        <div class="flash-face front">
          ${production ? html`<div class="tag">Comment dit-on en anglais ?</div><div class="flash-trans" style="font-size:1.7rem">${c.translation}</div>
            <input class="input answer-input mt" id="typed" placeholder="Tapez le mot anglais…" style="max-width:380px;text-align:center" autocomplete="off" spellcheck="false">`
            : html`<div class="flash-word">${c.word}</div>${c.ipa ? html`<div class="flash-ipa">${c.ipa}</div>` : ''}<div>${sayBtn(c.word, 20)}</div>
            <div class="faint mt" style="font-size:.85rem">Cliquez ou appuyez sur Espace pour voir la traduction</div>`}
        </div>
        <div class="flash-face back">
          <div class="flash-word" style="font-size:1.7rem">${c.word} ${sayBtn(c.word, 18)}</div>
          ${c.ipa ? html`<div class="flash-ipa">${c.ipa}${c.pos ? ' · ' + c.pos : ''}</div>` : ''}
          <div class="flash-trans">${c.translation}</div>
          <div id="typed-res"></div>
          ${c.example ? html`<div class="flash-ex">${c.example} ${sayBtn(c.example, 14)}</div>` : ''}
          ${c.example_fr ? html`<div class="faint" style="font-size:.85rem">${c.example_fr}</div>` : ''}
          ${(c.synonyms || []).length ? html`<div class="syn">Synonymes : ${c.synonyms.join(', ')}</div>` : ''}
        </div></div></div>
      <div class="grades" id="grades" style="visibility:hidden">${LABELS.map((l, g) => html`<button class="grade g${g}" data-g="${g}">${l}<small>${c.intervals[g]}</small></button>`)}</div>
    </div>`);
    bindSay(el);
    $$('[data-m]', el).forEach((b) => (b.onclick = () => { mode = b.dataset.m; localStorage.setItem('review-mode', mode); show(); }));
    const fc = $('#fc', el);
    let flipped = false;
    const flip = () => {
      if (flipped) return;
      flipped = true;
      if (production) {
        const typed = $('#typed', el).value;
        const ok = norm(typed) && (norm(typed) === norm(c.word) || norm(c.word).split(/\s*[–,/]\s*/).includes(norm(typed)));
        mount($('#typed-res', el), html`<span class="badge ${ok ? 'good' : 'bad'}">${ok ? 'Bonne réponse' : `Votre réponse : ${typed || '—'}`}</span>`);
        $(`[data-g="${ok ? 2 : 0}"]`, el).classList.add('suggest');
      }
      fc.classList.add('flipped');
      $('#grades', el).style.visibility = 'visible';
      if (ttsSupported && localStorage.getItem('auto-say') !== '0') speak(c.word.replace(/ – /g, ', '));
    };
    fc.onclick = (e) => { if (!e.target.closest('input,button')) flip(); };
    const typed = $('#typed', el);
    if (typed) { typed.focus(); typed.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); flip(); } }); }
    const grade = async (g) => {
      if (!flipped) return;
      try {
        await post(`/vocab/cards/${c.id}/review`, { grade: g, session_id: session });
      } catch (e) { toast(e.message, 'bad'); return; }
      queue.shift();
      if (g === 0) queue.push(c); // revient en fin de séance
      else { done += 1; if (g >= 2) good += 1; }
      show();
    };
    $$('[data-g]', el).forEach((b) => (b.onclick = () => grade(+b.dataset.g)));
    keyH = (e) => {
      if (!el.isConnected) return document.removeEventListener('keydown', keyH);
      if (document.activeElement && document.activeElement.id === 'typed' && !flipped) return;
      if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); flip(); }
      if (/^[1-4]$/.test(e.key)) grade(+e.key - 1);
    };
    document.addEventListener('keydown', keyH);
  };
  show();
  return () => document.removeEventListener('keydown', keyH);
}

// ---------------------------------------------------------------- liste des cartes
async function deckPage(el) {
  mount(el, loading());
  const d = await get('/vocab/deck');
  const now = Date.now();
  const status = (c) => c.interval >= 21 ? ['good', 'Maîtrisé'] : c.interval >= 4 ? ['accent', 'Retenu'] : c.reps ? ['warn', 'En cours'] : ['', 'Nouveau'];
  const draw = (filter = '') => {
    const f = filter.toLowerCase();
    const cards = d.cards.filter((c) => !f || c.word.toLowerCase().includes(f) || (c.translation || '').toLowerCase().includes(f));
    mount($('#list', el), html`${cards.length ? cards.map((c) => {
      const [cls, lab] = status(c);
      const due = new Date(c.due).getTime();
      return html`<tr><td>${sayBtn(c.word, 15)}</td><td><b>${c.word}</b></td><td>${c.translation}</td>
        <td><span class="badge ${cls}">${lab}</span></td>
        <td class="num">${due <= now ? 'maintenant' : new Date(c.due).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' })}</td>
        <td class="num">${c.reps}</td><td><button class="btn ghost icon sm" data-del="${c.id}" title="Supprimer">${icon('trash', 15)}</button></td></tr>`;
    }) : html`<tr><td colspan="7" class="empty">Aucune carte.</td></tr>`}`);
    bindSay(el);
    $$('[data-del]', el).forEach((b) => (b.onclick = async () => {
      if (!(await confirmDialog('Supprimer cette carte ?', 'Son historique de révision sera supprimé.', { okLabel: 'Supprimer', danger: true }))) return;
      await del('/vocab/cards/' + b.dataset.del);
      d.cards = d.cards.filter((x) => x.id !== +b.dataset.del);
      draw($('#q', el).value);
      refreshChrome();
    }));
  };
  mount(el, html`<div class="crumbs"><a href="#/vocab">Vocabulaire</a> › Mes cartes</div>
    <div class="page-head"><div><h1>Mes cartes</h1><p>${plural(d.cards.length, 'carte')}</p></div>
      <div class="row"><input class="input" id="q" placeholder="Rechercher…" style="width:220px"><button class="btn primary" id="add">${icon('plus', 16)} Ajouter</button></div></div>
    <div class="card"><div class="table-wrap"><table class="table"><thead><tr><th></th><th>Anglais</th><th>Français</th><th>Statut</th><th class="num">Prochaine révision</th><th class="num">Révisions</th><th></th></tr></thead>
    <tbody id="list"></tbody></table></div></div>`);
  $('#q', el).oninput = (e) => draw(e.target.value);
  $('#add', el).onclick = () => addWordModal(() => deckPage(el));
  draw();
}

// ---------------------------------------------------------------- verbes irréguliers
async function irregular(el) {
  mount(el, loading());
  const d = await get('/vocab/irregular-quiz?count=10');
  runExercises(el, d.items, { title: 'Verbes irréguliers', sessionKind: 'vocab', onExit: () => (location.hash = '#/vocab'),
    onRestart: (w) => runExercises(el, w, { title: 'Verbes irréguliers', sessionKind: 'vocab', onExit: () => (location.hash = '#/vocab') }),
    onMore: () => irregular(el) });
}
