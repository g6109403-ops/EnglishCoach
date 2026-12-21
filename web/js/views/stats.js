// Statistiques : calculées uniquement à partir de vos vraies réponses enregistrées.
import { get } from '../api.js';
import { $, $$, dateFr, duration, html, icon, loading, mount, pct } from '../ui.js';
import { barChart, dataTable, hbars, lineChart } from '../charts.js';

const KIND_FR = { grammar: 'Grammaire', vocab: 'Vocabulaire', reading: 'Lecture', listening: 'Écoute', chat: 'Conversation', mistakes: 'Correction d\'erreurs', speaking: 'Prononciation' };
const CAT_FR = { grammar: 'Grammaire', tense: 'Temps / conjugaison', vocabulary: 'Vocabulaire', spelling: 'Orthographe', word_order: 'Ordre des mots', preposition: 'Prépositions', article: 'Articles', other: 'Autre' };

export async function render(el) {
  mount(el, loading());
  const d = await get('/stats');
  const T = d.totals;
  const series = d.series;
  const short = (day) => new Date(day + 'T12:00').toLocaleDateString('fr-FR', { day: 'numeric', month: 'numeric' });
  const long = (day) => new Date(day + 'T12:00').toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' });
  const S = d.skills;
  const chatErr = Object.entries(d.chat_errors).sort((a, b) => b[1] - a[1]);
  const chatErrTotal = chatErr.reduce((a, [, n]) => a + n, 0);
  const empty = !T.exercises && !T.reviews && !T.chat_messages;
  mount(el, html`
    <div class="page-head"><div><h1>Statistiques</h1><p>Toutes les données proviennent de vos réponses réelles, enregistrées sur ce PC.</p></div></div>
    ${empty ? html`<div class="alert info mb"><span class="ico">${icon('info', 18)}</span><div>Pas encore de données : faites quelques exercices, révisions ou conversations et vos statistiques apparaîtront ici.</div></div>` : ''}
    <div class="grid g4 mb">
      <div class="card tile"><div class="label">${icon('target', 14)} Niveau</div><div class="value">${d.level.level}</div><div class="sub">estimation récente : ${d.level.estimate}</div></div>
      <div class="card tile"><div class="label">${icon('cards', 14)} Mots retenus</div><div class="value">${T.words_learned}</div><div class="sub">${T.words_mastered} maîtrisés · ${T.cards} cartes</div></div>
      <div class="card tile"><div class="label">${icon('check', 14)} Exercices réalisés</div><div class="value">${T.exercises}</div><div class="sub">réussite ${pct(T.accuracy)}</div></div>
      <div class="card tile"><div class="label">${icon('clock', 14)} Temps d'étude</div><div class="value" style="font-size:1.5rem">${duration(T.seconds)}</div><div class="sub">temps actif mesuré</div></div>
      <div class="card tile"><div class="label">${icon('flame', 14)} Série</div><div class="value">${d.streak.current} j</div><div class="sub">record : ${d.streak.best} j</div></div>
      <div class="card tile"><div class="label">${icon('chat', 14)} Conversation</div><div class="value">${T.chat_messages}</div><div class="sub">messages · ${T.chat_sessions} conversations</div></div>
      <div class="card tile"><div class="label">${icon('doc', 14)} Textes lus</div><div class="value">${T.texts_read}</div><div class="sub">avec questions corrigées</div></div>
      <div class="card tile"><div class="label">${icon('zap', 14)} XP total</div><div class="value">${T.xp}</div><div class="sub">${T.reviews} révisions de cartes</div></div>
    </div>
    <div class="grid g2 mb">
      <div class="card"><div class="card-head"><h3>Minutes d'étude par jour (30 j)</h3><button class="btn ghost sm" data-table="t1">Données</button></div>
        <div id="c1"></div><div id="t1" hidden class="mt"></div></div>
      <div class="card"><div class="card-head"><h3>Taux de réussite par jour (30 j)</h3><button class="btn ghost sm" data-table="t2">Données</button></div>
        <div id="c2"></div><div id="t2" hidden class="mt"></div></div>
    </div>
    <div class="grid g2 mb">
      <div class="card"><h3>Compétences</h3><p class="faint" style="font-size:.82rem">Réussite récente par compétence (écoute et prononciation : part des mots correctement reconnus).</p>
        ${hbars([
          { label: 'Grammaire', value: S.grammar.value, n: S.grammar.n },
          { label: 'Vocabulaire', value: S.vocabulary.value, n: S.vocabulary.n },
          { label: 'Lecture', value: S.reading.value, n: S.reading.n },
          { label: 'Écoute', value: S.listening.value, n: S.listening.n },
          { label: 'Prononciation', value: S.speaking.value, n: S.speaking.n },
          { label: 'Messages sans faute', value: S.conversation.value, n: S.conversation.n },
        ])}</div>
      <div class="card"><h3>Maîtrise par thème de grammaire</h3>
        ${hbars(d.topics.filter((t) => t.attempts).map((t) => ({ label: t.title, value: t.mastery, n: t.attempts })))}
        ${d.topics.some((t) => t.attempts) ? '' : html`<p class="faint">Aucun exercice de grammaire pour l'instant.</p>`}</div>
    </div>
    <div class="grid g2 mb">
      <div class="card"><h3>${icon('star', 16)} Points forts</h3>
        ${d.strong.length ? d.strong.map((w) => html`<div class="row between" style="padding:4px 0"><span>${w.title}</span><span class="badge good">${pct(w.mastery)}</span></div>`) : html`<p class="faint" style="font-size:.88rem">À déterminer (au moins 5 réponses par thème).</p>`}
        <h3 class="mt">${icon('alert', 16)} Points faibles</h3>
        ${d.weak.length ? d.weak.map((w) => html`<a class="row between" style="padding:4px 0;color:inherit" href="#/grammar/${w.id}"><span>${w.title}</span><span class="badge warn">${pct(w.mastery)}</span></a>`) : html`<p class="faint" style="font-size:.88rem">Aucun pour l'instant.</p>`}</div>
      <div class="card"><h3>Erreurs relevées en conversation</h3>
        ${chatErr.length ? hbars(chatErr.map(([k, n]) => ({ label: CAT_FR[k] || k, value: n / chatErrTotal, n }))) : html`<p class="faint" style="font-size:.88rem">Aucune erreur relevée (ou pas encore de conversation).</p>`}
        ${chatErr.length ? html`<p class="faint" style="font-size:.8rem">Répartition des ${chatErrTotal} erreurs par catégorie.</p>` : ''}
        ${d.level_history.length ? html`<h3 class="mt">Évolution du niveau</h3>${d.level_history.map((l) => html`<div class="row between" style="padding:3px 0"><span>${dateFr(l.day, { day: 'numeric', month: 'long', year: 'numeric' })} <span class="faint">(${l.reason})</span></span><span class="badge accent lvl">${l.level}</span></div>`)}` : ''}</div>
    </div>
    <div class="card"><h3>Historique des dernières sessions</h3>
      ${d.history.length ? html`<div class="table-wrap"><table class="table"><thead><tr><th>Date</th><th>Activité</th><th>Détail</th><th class="num">Réponses</th><th class="num">Réussite</th><th class="num">XP</th></tr></thead><tbody>
        ${d.history.map((h) => html`<tr><td>${dateFr(h.started, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</td><td>${KIND_FR[h.kind] || h.kind}</td><td>${h.title}</td>
          <td class="num">${h.total}</td><td class="num">${h.total ? pct(h.correct / h.total) : '—'}</td><td class="num">${h.xp}</td></tr>`)}</tbody></table></div>`
        : html`<p class="faint">Aucune session pour l'instant.</p>`}</div>`);
  barChart($('#c1', el), series.map((s) => ({ label: short(s.day), value: s.minutes, tip: long(s.day) })), { unit: 'min', labelEvery: 5, format: (v) => (Math.round(v * 10) / 10).toString() });
  lineChart($('#c2', el), series.map((s) => ({ label: short(s.day), value: s.accuracy, tip: `${long(s.day)} · ${s.answers} réponses` })), { labelEvery: 5 });
  mount($('#t1', el), dataTable(['Jour', 'Minutes', 'XP'], series.filter((s) => s.minutes || s.xp).map((s) => [long(s.day), s.minutes, s.xp])));
  mount($('#t2', el), dataTable(['Jour', 'Réponses', 'Réussite'], series.filter((s) => s.answers).map((s) => [long(s.day), s.answers, pct(s.accuracy)])));
  $$('[data-table]', el).forEach((b) => (b.onclick = () => { const t = $('#' + b.dataset.table, el); t.hidden = !t.hidden; }));
  const onResize = () => {
    barChart($('#c1', el), series.map((s) => ({ label: short(s.day), value: s.minutes, tip: long(s.day) })), { unit: 'min', labelEvery: 5, format: (v) => (Math.round(v * 10) / 10).toString() });
    lineChart($('#c2', el), series.map((s) => ({ label: short(s.day), value: s.accuracy, tip: `${long(s.day)} · ${s.answers} réponses` })), { labelEvery: 5 });
  };
  window.addEventListener('resize', onResize);
  return () => window.removeEventListener('resize', onResize);
}
