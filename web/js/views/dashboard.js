// Accueil : objectif du jour, plan personnalisé, niveau, activité de la semaine.
import { get, post } from '../api.js';
import { app, refreshChrome } from '../app.js';
import { $, duration, html, icon, levelBadge, LEVEL_NAMES, loading, mount, pct, raw, toast } from '../ui.js';
import { barChart, ring } from '../charts.js';

export function taskList(plan) {
  return html`<div class="tasks">${plan.tasks.map((t) => html`<a class="task ${t.done ? 'done' : ''}" href="${t.link}">
    <div class="t-ico">${icon(t.done ? 'check' : t.icon, 18)}</div>
    <div class="t-body"><div class="t-title">${t.title}</div><div class="t-detail">${t.detail}</div></div>
    <div class="t-prog">${t.progress}</div>${icon('right', 16, 'faint')}</a>`)}</div>`;
}

export function levelCard(lv) {
  const sug = lv.suggestion;
  return html`<div class="card">
    <div class="card-head"><h3>${icon('target', 17)} Mon niveau</h3><a class="btn ghost sm" href="#/path">Parcours ${icon('right', 14)}</a></div>
    <div class="row nowrap"><div class="level-big" style="font-size:3rem">${lv.level}</div>
      <div><b>${LEVEL_NAMES[lv.level]}</b><div class="faint" style="font-size:.84rem">Niveau de travail</div>
      ${lv.estimate !== lv.level ? html`<div style="font-size:.84rem">Estimation récente : <b>${lv.estimate}</b></div>` : ''}</div></div>
    ${lv.reasons.length ? html`<div class="faint mt-s" style="font-size:.8rem">${lv.reasons.join(' · ')}</div>` : html`<div class="faint mt-s" style="font-size:.8rem">L'estimation s'affinera avec vos exercices et vos conversations.</div>`}
    ${sug ? html`<div class="alert ${sug === 'up' ? 'good' : 'warn'} mt"><span class="ico">${icon(sug === 'up' ? 'trophy' : 'info', 18)}</span><div>
      <p>${sug === 'up' ? `Vos résultats montrent que vous êtes prêt(e) pour le niveau ${lv.estimate}.` : `Le niveau ${lv.level} semble un peu difficile en ce moment : passer en ${lv.estimate} rendrait l'entraînement plus efficace.`}</p>
      <button class="btn sm mt-s" data-setlevel="${lv.estimate}">Passer en ${lv.estimate}</button></div></div>` : ''}
  </div>`;
}

export function bindLevel(root, after) {
  const b = root.querySelector('[data-setlevel]');
  if (b) b.onclick = async () => {
    await post('/settings', { level: b.dataset.setlevel });
    toast('Nouveau niveau : ' + b.dataset.setlevel, 'good');
    await refreshChrome();
    after();
  };
}

export async function render(el) {
  mount(el, loading());
  const d = await get('/dashboard');
  const s = d.settings;
  const t = d.today;
  const hour = new Date().getHours();
  const hello = hour < 5 ? 'Bonsoir' : hour < 18 ? 'Bonjour' : 'Bonsoir';
  const name = s.name ? ' ' + s.name : '';
  const weekDays = d.week.map((w) => ({ label: new Date(w.day + 'T12:00').toLocaleDateString('fr-FR', { weekday: 'short' }).replace('.', ''), value: w.minutes, tip: `${new Date(w.day + 'T12:00').toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })} · ${w.answers} réponses` }));
  mount(el, html`
    <div class="card pad-lg hero mb">
      <div>
        <div class="tag">${new Date().toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })}</div>
        <h1>${hello}${name} !</h1>
        <p class="muted" style="margin:0">${t.goal_done ? 'Objectif du jour atteint, bravo ! Chaque minute de plus consolide vos acquis.'
          : d.plan.done ? `Encore ${Math.max(1, t.goal_minutes - t.minutes)} min pour atteindre votre objectif du jour.`
          : `Votre plan du jour est prêt : ${d.plan.total} activités choisies selon votre niveau et vos points faibles.`}</p>
        <div class="row mt">
          <span class="streak-pill ${d.streak.today_done ? 'on' : ''}">${icon('flame', 16)} ${d.streak.current} jour${d.streak.current > 1 ? 's' : ''} de suite</span>
          <span class="streak-pill">${icon('zap', 16)} ${t.xp} XP aujourd'hui</span>
          <span class="streak-pill">${icon('clock', 16)} Semaine : ${t.week_active_days}/${t.week_goal_days} jours</span>
        </div>
      </div>
      <div class="ring">${ring(t.goal_minutes ? t.seconds / (t.goal_minutes * 60) : 0)}<div class="ring-txt"><div><b>${t.minutes}</b><span>/ ${t.goal_minutes} min</span></div></div></div>
    </div>
    ${!d.ai.configured ? html`<div class="alert info mb"><span class="ico">${icon('key', 18)}</span><div><div class="title">Activez le professeur IA</div>
      <p>Ajoutez votre clé API Gemini gratuite pour débloquer la conversation, les exercices illimités et la correction intelligente. Tout le reste fonctionne déjà hors ligne.</p>
      <a class="btn sm primary mt-s" href="#/settings">Configurer Gemini</a></div></div>` : ''}
    <div class="grid" style="grid-template-columns:minmax(0,1.5fr) minmax(0,1fr)" id="dg">
      <div class="stack">
        <div class="card"><div class="card-head"><h2>${icon('list', 18)} Plan du jour</h2><span class="badge ${d.plan.done === d.plan.total ? 'good' : ''}">${d.plan.done}/${d.plan.total}</span></div>${taskList(d.plan)}</div>
        <div class="grid g2">
          <a class="card clickable" style="color:inherit;text-decoration:none" href="#/chat"><div class="row nowrap"><div class="ico-tile">${icon('chat', 19)}</div><div><b>Converser</b><div class="faint" style="font-size:.84rem">Professeur IA disponible 24 h/24</div></div></div></a>
          <a class="card clickable" style="color:inherit;text-decoration:none" href="#/vocab/review"><div class="row nowrap"><div class="ico-tile">${icon('cards', 19)}</div><div><b>Réviser ${d.due_cards ? d.due_cards + ' cartes' : 'mes cartes'}</b><div class="faint" style="font-size:.84rem">Répétition espacée</div></div></div></a>
        </div>
        <div class="card"><div class="card-head"><h3>${icon('chart', 17)} Minutes d'étude — 7 derniers jours</h3><a class="btn ghost sm" href="#/stats">Statistiques ${icon('right', 14)}</a></div><div id="week"></div></div>
      </div>
      <div class="stack">
        ${levelCard(d.level)}
        <div class="card"><h3>${icon('target', 17)} Points à travailler</h3>
          ${d.weak.length ? d.weak.map((w) => html`<a class="row between nowrap" style="color:inherit;padding:6px 0" href="#/grammar/${w.id}"><span>${w.title}</span><span class="badge warn">${pct(w.mastery)}</span></a>`)
            : html`<p class="faint" style="font-size:.88rem;margin:0">Aucun point faible détecté pour l'instant. Ils apparaîtront ici dès que vos exercices en révéleront.</p>`}
          ${d.strong.length ? html`<h3 class="mt">${icon('star', 17)} Points forts</h3>${d.strong.map((w) => html`<div class="row between nowrap" style="padding:4px 0"><span>${w.title}</span><span class="badge good">${pct(w.mastery)}</span></div>`)}` : ''}
        </div>
        <div class="grid g2">
          <div class="card tile"><div class="label">Mots retenus</div><div class="value">${d.totals.words_learned}</div><div class="sub">${d.totals.cards} cartes</div></div>
          <div class="card tile"><div class="label">Réussite</div><div class="value">${pct(d.totals.accuracy)}</div><div class="sub">${d.totals.exercises} réponses</div></div>
          <div class="card tile"><div class="label">Temps total</div><div class="value" style="font-size:1.4rem">${duration(d.totals.seconds)}</div></div>
          <div class="card tile"><div class="label">Record de série</div><div class="value">${d.streak.best} j</div></div>
        </div>
      </div>
    </div>`);
  if (window.innerWidth < 980) $('#dg', el).style.gridTemplateColumns = '1fr';
  barChart($('#week', el), weekDays, { height: 150, unit: 'min', format: (v) => (Math.round(v * 10) / 10).toString() });
  bindLevel(el, () => render(el));
  return null;
}
export { raw };
