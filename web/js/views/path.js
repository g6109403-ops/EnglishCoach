// Parcours personnalisé : plan du jour, objectifs, étapes du niveau, test de niveau.
import { get, post } from '../api.js';
import { app, refreshChrome } from '../app.js';
import { $, $$, dateFr, html, icon, LEVEL_NAMES, LEVELS, loading, mount, pct, raw, toast } from '../ui.js';
import { bindLevel, levelCard, taskList } from './dashboard.js';

const NODE_ICONS = { grammar: 'book', vocab: 'cards', reading: 'doc', listening: 'headphones', chat: 'chat' };

export async function render(el, params) {
  mount(el, loading());
  let viewLevel = null;
  const draw = async () => {
    const d = await get('/path' + (viewLevel ? '?level=' + viewLevel : ''));
    const p = d.path;
    const t = d.today;
    const s = app.state.settings;
    const c = 2 * Math.PI * 25;
    mount(el, html`
      <div class="page-head"><div><h1>Mon parcours</h1><p>Un programme construit à partir de votre niveau et de vos vrais résultats.</p></div>
        <a class="btn" href="#/onboarding" id="retest">${icon('redo', 16)} Refaire le test de niveau</a></div>
      <div class="grid" style="grid-template-columns:minmax(0,1.3fr) minmax(0,1fr)" id="pg">
        <div class="stack">
          <div class="card"><div class="card-head"><h2>${icon('list', 18)} Aujourd'hui</h2><span class="badge">${d.plan.done}/${d.plan.total}</span></div>${taskList(d.plan)}</div>
          <div class="card">
            <div class="card-head"><h2>${icon('flag', 18)} Étapes du niveau ${p.level}</h2>
              <select class="input" id="lv" style="width:auto">${LEVELS.map((l) => html`<option value="${l}" ${l === p.level ? raw('selected') : ''}>${l} — ${LEVEL_NAMES[l]}</option>`)}</select></div>
            <div class="row mb"><div class="bar" style="flex:1;height:10px"><span style="width:${Math.round(p.progress * 100)}%"></span></div><b>${pct(p.progress)}</b></div>
            <p class="faint" style="font-size:.86rem">${p.done}/${p.total} étapes validées. Une étape est validée quand vos résultats le prouvent (pas simplement en cliquant).
              ${p.progress >= 0.8 && p.level === s.level ? ' Vous pouvez passer au niveau suivant !' : ''}</p>
            <div class="path">${p.nodes.map((n) => html`<a class="path-node ${n.done ? 'done' : ''}" href="${n.link}">
              <div class="dot">${raw(n.done ? '' : `<svg class="prog" width="54" height="54" viewBox="0 0 54 54"><circle cx="27" cy="27" r="25" fill="none" stroke="var(--accent)" stroke-width="3" stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - n.progress)}"/></svg>`)}${icon(n.done ? 'check' : NODE_ICONS[n.type], 20)}</div>
              <div><div class="pn-title">${n.title}</div><div class="pn-detail">${n.detail}</div></div></a>`)}</div>
          </div>
        </div>
        <div class="stack">
          ${levelCard(d.level)}
          <div class="card"><h3>${icon('target', 17)} Mes objectifs</h3>
            <div class="field mt-s"><label>Objectif quotidien</label>
              <div class="row nowrap"><select class="input" id="dm">${[5, 10, 15, 20, 30, 45, 60].map((m) => html`<option value="${m}" ${m === t.goal_minutes ? raw('selected') : ''}>${m} minutes par jour</option>`)}</select></div>
              <div class="bar mt-s ${t.goal_done ? 'good' : ''}"><span style="width:${Math.min(100, (t.seconds / (t.goal_minutes * 60)) * 100)}%"></span></div>
              <div class="hint">Aujourd'hui : ${t.minutes} min</div></div>
            <div class="field mt"><label>Objectif hebdomadaire</label>
              <select class="input" id="wd">${[2, 3, 4, 5, 6, 7].map((m) => html`<option value="${m}" ${m === t.week_goal_days ? raw('selected') : ''}>${m} jours d'étude par semaine</option>`)}</select>
              <div class="bar mt-s ${t.week_active_days >= t.week_goal_days ? 'good' : ''}"><span style="width:${Math.min(100, (t.week_active_days / t.week_goal_days) * 100)}%"></span></div>
              <div class="hint">Cette semaine : ${t.week_active_days}/${t.week_goal_days} jours (un jour compte si vous atteignez la moitié de l'objectif quotidien) · ${t.week_minutes} min · ${t.week_exercises} réponses</div></div>
          </div>
          <div class="card"><h3>${icon('alert', 17)} Points faibles détectés</h3>
            ${d.weak.length ? d.weak.map((w) => html`<a class="row between nowrap" style="color:inherit;padding:6px 0" href="#/grammar/${w.id}"><span>${w.title}</span><span class="badge warn">${pct(w.mastery)}</span></a>`)
              : html`<p class="faint" style="font-size:.88rem;margin:0">Rien à signaler pour l'instant.</p>`}
            <a class="btn sm mt" href="#/grammar/mistakes">${icon('redo', 15)} Carnet d'erreurs</a></div>
          ${d.placements.length ? html`<div class="card"><h3>${icon('flag', 17)} Tests de niveau</h3>${d.placements.map((pl) => html`<div class="row between" style="padding:4px 0"><span>${dateFr(pl.ts, { day: 'numeric', month: 'long', year: 'numeric' })}</span><span class="badge accent lvl">${pl.level}</span></div>`)}</div>` : ''}
        </div>
      </div>`);
    if (window.innerWidth < 980) $('#pg', el).style.gridTemplateColumns = '1fr';
    $('#lv', el).onchange = (e) => { viewLevel = e.target.value; draw(); };
    $('#dm', el).onchange = async (e) => { await post('/settings', { daily_minutes: +e.target.value }); toast('Objectif mis à jour', 'good'); await refreshChrome(); draw(); };
    $('#wd', el).onchange = async (e) => { await post('/settings', { weekly_days: +e.target.value }); toast('Objectif mis à jour', 'good'); await refreshChrome(); draw(); };
    $('#retest', el).onclick = (e) => { e.preventDefault(); sessionStorage.setItem('retest', '1'); location.hash = '#/onboarding'; };
    bindLevel(el, draw);
  };
  await draw();
}
