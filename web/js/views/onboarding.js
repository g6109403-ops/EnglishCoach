// Premier lancement : accueil, test de niveau adaptatif (grammaire, vocabulaire, lecture, écoute), résultat.
import { post } from '../api.js';
import { app, refreshChrome } from '../app.js';
import { $, $$, errorBox, html, icon, LEVEL_NAMES, levelOptions, loading, mount, raw } from '../ui.js';
import { speak, ttsSupported, voicesReady } from '../speech.js';

const SKILL_FR = { grammar: 'Grammaire', vocabulary: 'Vocabulaire', reading: 'Compréhension écrite', listening: 'Compréhension orale' };
const LEVEL_DESC = {
  A1: "Vous comprenez des expressions familières et des phrases très simples. Le parcours commence par les bases : présent, vocabulaire courant, phrases essentielles.",
  A2: "Vous pouvez communiquer lors de tâches simples et habituelles. Prochaine étape : maîtriser les temps du passé et du futur et enrichir le vocabulaire du quotidien.",
  B1: "Vous vous débrouillez dans la plupart des situations courantes. Objectif : fiabiliser le present perfect, les conditionnels et le passif, et gagner en aisance à l'oral.",
  B2: "Vous comprenez des textes complexes et conversez avec spontanéité. Objectif : précision grammaticale, discours rapporté, vocabulaire plus riche et nuancé.",
  C1: "Vous vous exprimez couramment et de façon structurée. Objectif : nuances, registres, expressions idiomatiques et anglais académique.",
  C2: "Vous comprenez pratiquement tout. Objectif : affiner le style, l'idiomatique et la subtilité de l'expression.",
};

export async function render(el) {
  const retest = app.state.settings.onboarded;
  let name = app.state.settings.name || '';
  let start = 'A2';
  const welcome = () => {
    mount(el, html`<div class="onb">
      <div class="onb-hero"><div class="brand-logo">EN</div>
        <h1>${retest ? 'Test de niveau' : 'Bienvenue dans English Coach'}</h1>
        <p class="muted">${retest ? 'Refaites le test pour mesurer vos progrès. Votre parcours sera ajusté au résultat.'
          : 'Votre professeur particulier d\'anglais, disponible à tout moment. Commençons par évaluer votre niveau (environ 5 à 10 minutes) pour construire un parcours adapté.'}</p></div>
      <div class="card pad-lg">
        ${retest ? '' : html`<div class="field mb"><label>Comment vous appelez-vous ? (facultatif)</label><input class="input" id="name" value="${name}" placeholder="Votre prénom"></div>`}
        <div class="label-sm">Comment estimez-vous votre anglais aujourd'hui ?</div>
        <div class="grid g2 mt-s">${[['A1', 'Je débute', 'Je connais quelques mots'], ['A2', 'Je me débrouille un peu', 'Phrases simples du quotidien'],
          ['B1', 'Je suis à l\'aise', 'Je comprends l\'essentiel et je discute'], ['B2', 'Très à l\'aise', 'Films, articles, discussions complexes']].map(([l, t, d]) =>
          html`<button class="choice ${start === l ? 'on' : ''}" data-l="${l}"><div><b>${t}</b><small>${d}</small></div></button>`)}</div>
        <p class="faint mt" style="font-size:.84rem">${icon('info', 13)} Le test est adaptatif : il monte ou descend de niveau selon vos réponses. Il évalue la grammaire, le vocabulaire, la lecture${ttsSupported ? ' et l\'écoute (activez le son)' : ''}. Ne trichez pas : un niveau juste rend l'apprentissage plus efficace !</p>
        <div class="row mt between"><button class="btn ghost" id="skip">Je préfère choisir mon niveau</button>
          <button class="btn primary lg" id="go">Commencer le test ${icon('right', 18)}</button></div>
      </div></div>`);
    $$('[data-l]', el).forEach((b) => (b.onclick = () => { start = b.dataset.l; $$('[data-l]', el).forEach((x) => x.classList.toggle('on', x === b)); }));
    $('#go', el).onclick = async () => {
      if ($('#name', el)) { name = $('#name', el).value.trim(); await post('/settings', { name }); }
      test();
    };
    $('#skip', el).onclick = () => manual();
  };

  const manual = () => {
    mount(el, html`<div class="onb"><div class="card pad-lg"><h2>Choisir mon niveau</h2>
      <div class="field"><label>Niveau</label><select class="input" id="lvl">${levelOptions(app.state.settings.level || 'B1')}</select></div>
      <p class="muted mt-s" style="font-size:.88rem">Vous pourrez repasser le test à tout moment depuis « Mon parcours ». L'application vous proposera aussi de changer de niveau si vos résultats le justifient.</p>
      <div class="row mt between"><button class="btn ghost" id="back">${icon('left', 16)} Retour</button><button class="btn primary" id="ok">Valider</button></div></div></div>`);
    $('#back', el).onclick = welcome;
    $('#ok', el).onclick = async () => {
      if ($('#name', el)) await post('/settings', { name: $('#name', el).value.trim() });
      await post('/settings', { level: $('#lvl', el).value, onboarded: true });
      await refreshChrome();
      location.hash = '#/dashboard';
    };
  };

  const answers = [];
  let asked = 0;
  const test = async () => {
    mount(el, loading('Préparation du test…'));
    await voicesReady;
    step();
  };
  const step = async () => {
    let r;
    try { r = await post('/placement/step', { start_level: start, answers }); }
    catch (e) { mount(el, html`<div class="onb card">${errorBox(e)}</div>`); return; }
    if (r.done) return result(r.result);
    block(r.items);
  };
  const block = (items) => {
    let i = 0;
    const show = () => {
      if (i >= items.length) { mount(el, loading('Analyse de vos réponses…')); return step(); }
      const it = items[i];
      const listening = it.skill === 'listening';
      mount(el, html`<div class="onb">
        <div class="ex-top"><span class="badge accent">${SKILL_FR[it.skill]}</span><div class="bar"><span style="width:${Math.min(95, asked * 3.2)}%"></span></div><span class="muted" style="font-size:.85rem">Question ${asked + 1}</span></div>
        <div class="card ex-card">
          ${it.passage ? html`<div class="passage">${it.passage}</div>` : ''}
          ${listening ? html`<div class="row mb">${ttsSupported ? html`<button class="big-play" id="play" style="width:60px;height:60px">${icon('volume', 24)}</button>
              <div><b>Écoutez l'enregistrement</b><div class="faint" style="font-size:.85rem">Vous pouvez le réécouter.</div></div>`
            : html`<div class="alert warn"><span class="ico">${icon('alert', 18)}</span><div>Audio indisponible dans ce navigateur : voici le texte. <div class="passage mt-s">${it.audio}</div></div></div>`}</div>` : ''}
          <div class="ex-prompt"><span class="txt">${it.question.replace(/« /g, '«\u00a0').replace(/ »/g, '\u00a0»')}</span></div>
          <div class="options">${it.options.map((o, k) => html`<button class="option" data-o="${o}"><span class="key">${k + 1}</span><span>${o}</span></button>`)}</div>
          <div class="ex-actions"><button class="btn ghost" id="idk">Je ne sais pas</button><span class="faint" style="font-size:.8rem">${raw('Touches <kbd>1</kbd>–<kbd>4</kbd>')}</span></div>
        </div></div>`);
      const pick = (val) => {
        document.removeEventListener('keydown', keys);
        answers.push({ id: it.id, answer: val });
        asked += 1; i += 1;
        show();
      };
      $$('.option', el).forEach((b) => (b.onclick = () => { b.classList.add('sel'); setTimeout(() => pick(b.dataset.o), 120); }));
      $('#idk', el).onclick = () => pick('');
      const keys = (e) => { if (/^[1-4]$/.test(e.key)) { const b = $$('.option', el)[+e.key - 1]; if (b) b.click(); } };
      document.addEventListener('keydown', keys);
      const play = $('#play', el);
      if (play) { play.onclick = () => speak(it.audio, { rate: 0.95 }); setTimeout(() => speak(it.audio, { rate: 0.95 }), 300); }
    };
    show();
  };
  const result = async (res) => {
    await refreshChrome();
    const sk = res.skills;
    mount(el, html`<div class="onb"><div class="card pad-lg center">
      <div class="tag">Votre niveau estimé (CECRL)</div>
      <div class="level-big mt">${res.level}</div><h2>${LEVEL_NAMES[res.level]}</h2>
      <p class="muted" style="max-width:560px;margin:0 auto">${LEVEL_DESC[res.level]}</p>
      <div style="text-align:left;max-width:520px;margin:22px auto 0">
        ${Object.entries(sk).map(([k, v]) => html`<div class="hbar"><span>${SKILL_FR[k]}</span><div class="track"><div class="fill" style="width:${Math.round((v.correct / v.total) * 100)}%"></div></div><span class="v">${v.correct}/${v.total}</span></div>`)}
      </div>
      ${res.weakest_skill ? html`<p class="faint mt" style="font-size:.88rem">Compétence à renforcer en priorité : <b>${SKILL_FR[res.weakest_skill]}</b>. Votre plan quotidien en tiendra compte.</p>` : ''}
      <p class="faint" style="font-size:.82rem">Ce test donne une estimation : votre niveau sera affiné automatiquement à partir de vos exercices et conversations.</p>
      <div class="row mt" style="justify-content:center">
        ${!app.state.ai.configured ? html`<a class="btn" href="#/settings">${icon('key', 16)} Configurer Gemini</a>` : ''}
        <a class="btn primary lg" href="#/dashboard">Découvrir mon plan du jour ${icon('right', 18)}</a></div>
    </div></div>`);
  };

  sessionStorage.removeItem('retest');
  welcome();
}
