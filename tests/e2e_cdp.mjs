// Test de bout en bout : pilote Microsoft Edge (sans fenêtre) via le protocole DevTools,
// sans aucune dépendance (Node >= 22 : WebSocket et fetch intégrés).
//
// Usage : node tests/e2e_cdp.mjs <url_app> <dossier_sortie>
// Prérequis : l'application tourne avec --no-idle-exit et un faux Gemini (voir tests/run_e2e.ps1).
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, existsSync } from 'node:fs';
import { join } from 'node:path';

const APP = process.argv[2] || 'http://127.0.0.1:47830/';
const OUT = process.argv[3] || './e2e-out';
mkdirSync(OUT, { recursive: true });
const EDGE = ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
const PORT = 9333;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const edge = spawn(EDGE, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${join(OUT, 'profile')}`,
  '--no-first-run', '--no-default-browser-check', '--window-size=1366,900', 'about:blank'], { stdio: 'ignore' });

let ws, nextId = 1;
const pending = new Map();
const problems = [];
let expectAiErrors = false;
const log = [];
async function connect() {
  for (let i = 0; i < 40; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const page = list.find((t) => t.type === 'page');
      if (page) { ws = new WebSocket(page.webSocketDebuggerUrl); break; }
    } catch { /* pas prêt */ }
    await sleep(250);
  }
  await new Promise((r) => (ws.onopen = r));
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) { const { res, rej } = pending.get(m.id); pending.delete(m.id); m.error ? rej(new Error(m.error.message)) : res(m.result); }
    if (m.method === 'Runtime.exceptionThrown') problems.push('EXCEPTION: ' + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') problems.push('console.error: ' + m.params.args.map((a) => a.value ?? a.description).join(' '));
    // les 503 de l'étape « Gemini indisponible » sont voulus
    if (m.method === 'Log.entryAdded' && m.params.entry.level === 'error' && !/favicon/.test(m.params.entry.url || '')
        && !(expectAiErrors && /503/.test(m.params.entry.text))) problems.push('log: ' + m.params.entry.text + ' ' + (m.params.entry.url || ''));
  };
}
const send = (method, params = {}) => new Promise((res, rej) => { const id = nextId++; pending.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
async function ev(expr) {
  const r = await send('Runtime.evaluate', { expression: `(async () => { ${expr} })()`, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error('eval: ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
  return r.result.value;
}
async function waitFor(sel, ms = 8000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) {
    if (await ev(`return !!document.querySelector(${JSON.stringify(sel)})`)) return true;
    await sleep(120);
  }
  throw new Error('introuvable : ' + sel + ' (page ' + (await ev('return location.hash')) + ')');
}
const click = (sel) => ev(`const e=document.querySelector(${JSON.stringify(sel)}); if(!e) throw new Error('pas de ${sel.replace(/'/g, '')}'); e.click(); return true`);
const type = (sel, text) => ev(`const e=document.querySelector(${JSON.stringify(sel)}); e.focus(); e.value=${JSON.stringify(text)}; e.dispatchEvent(new Event('input',{bubbles:true})); return true`);
const text = (sel) => ev(`return (document.querySelector(${JSON.stringify(sel)})||{}).textContent||''`);
async function go(hash) { await ev(`location.hash=${JSON.stringify(hash)}; return 1`); await sleep(500); }
async function shot(name) {
  const r = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(join(OUT, name + '.png'), Buffer.from(r.data, 'base64'));
}
let step = 0;
async function check(name, fn) {
  step++;
  try { await fn(); log.push(`✔ ${step}. ${name}`); }
  catch (e) { log.push(`✘ ${step}. ${name} — ${e.message}`); problems.push(`ÉTAPE ÉCHOUÉE ${name}: ${e.message}`); try { await shot('FAIL-' + step); } catch { /* */ } }
}

try {
  await connect();
  await send('Runtime.enable'); await send('Log.enable'); await send('Page.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 1366, height: 900, deviceScaleFactor: 1, mobile: false });
  await send('Page.navigate', { url: APP });
  await sleep(1500);

  await check('Premier lancement → accueil du test de niveau', async () => {
    await waitFor('#go');
    if (!(await ev('return location.hash')).includes('onboarding')) throw new Error('pas de redirection');
    await shot('01-onboarding');
  });
  await check('Test de niveau adaptatif complet', async () => {
    await type('#name', 'Camille');
    await click('[data-l="B1"]');
    await click('#go');
    for (let i = 0; i < 40; i++) {
      await sleep(250);
      if (await ev('return !!document.querySelector(".level-big")')) break;
      // répond juste aux questions de grammaire, faux ailleurs (résultat réaliste)
      await ev(`const o=[...document.querySelectorAll('.option')]; if(o.length){ o[${i % 3}].click(); } return 1`);
      if (i === 2) await shot('02-placement-question');
    }
    await waitFor('.level-big', 10000);
    await shot('03-placement-result');
    log.push('   niveau obtenu : ' + (await text('.level-big')));
  });
  await check('Tableau de bord', async () => {
    await go('#/dashboard');
    await waitFor('.tasks');
    await sleep(400);
    await shot('04-dashboard');
  });
  await check('Clé API (faux Gemini) enregistrée depuis les paramètres', async () => {
    await go('#/settings');
    await waitFor('#key');
    await type('#key', 'AIzaGOOD_e2e_key_0000000000');
    await click('#savekey');
    await waitFor('#test', 8000);
    const t = await text('.alert');
    if (!t.includes('configurée')) throw new Error('statut: ' + t);
    if ((await ev('return document.body.innerHTML')).includes('AIzaGOOD_e2e_key_0000000000')) throw new Error('clé visible dans la page !');
    await click('#test');
    await waitFor('.alert.good', 5000);
    await shot('05-settings');
  });
  await check('Grammaire : fiche + exercices intégrés corrigés', async () => {
    await go('#/grammar');
    await waitFor('.topic-card');
    await shot('06-grammar-topics');
    await go('#/grammar/present_perfect');
    await waitFor('#builtin');
    await shot('07-grammar-rule');
    await click('#builtin');
    await waitFor('.ex-card');
    for (let q = 0; q < 8; q++) {
      await waitFor('#go');
      const isMcq = await ev('return !!document.querySelector(".option")');
      if (isMcq) await click('.option'); else { await type('#ans', q % 2 ? 'have lived' : 'I have never been'); await click('#go'); }
      await waitFor('.feedback', 8000);
      if (q === 0) await shot('08-exercise-feedback');
      await click('#go');
      await sleep(150);
    }
    await waitFor('.score-big');
    await shot('09-exercise-summary');
  });
  await check('Grammaire : exercices générés par l\'IA + correction d\'une réponse libre', async () => {
    await go('#/grammar/passive');
    await waitFor('#gen');
    await click('#gen');
    await waitFor('.ex-card', 10000);
    const fmt = await text('.ex-format .badge');
    log.push('   1er format IA : ' + fmt);
    for (let q = 0; q < 3; q++) {
      const isMcq = await ev('return !!document.querySelector(".option")');
      if (isMcq) await click('.option'); else { await type('#ans', 'A different but valid answer'); await click('#go'); }
      await waitFor('.feedback', 8000);
      await click('#go');
      await sleep(200);
    }
  });
  await check('Carnet d\'erreurs', async () => {
    await go('#/grammar/mistakes');
    await waitFor('.seg');
    await shot('10-mistakes');
  });
  await check('Vocabulaire : découverte, ajout, révision espacée', async () => {
    await go('#/vocab');
    await waitFor('.auto-grid');
    await shot('11-vocab-home');
    await go('#/vocab/discover/travel');
    await waitFor('#addall');
    await click('#addall');
    await sleep(1200);
    await go('#/vocab/review');
    await waitFor('#fc');
    await click('#fc');
    await sleep(600);
    await shot('12-flashcard-back');
    await click('[data-g="2"]');
    await sleep(500);
    await waitFor('#fc');
    await ev('document.dispatchEvent(new KeyboardEvent("keydown",{key:" "})); return 1');
    await sleep(300);
    await ev('document.dispatchEvent(new KeyboardEvent("keydown",{key:"1"})); return 1');
    await sleep(400);
  });
  await check('Vocabulaire : ajout manuel complété par l\'IA', async () => {
    await go('#/vocab/add');
    await waitFor('#enrich');
    await type('#w', 'serendipity');
    await click('#enrich');
    await sleep(1200);
    if (!(await ev('return document.querySelector("#t").value'))) throw new Error('traduction non remplie');
    await shot('13-add-word');
    await click('#save');
    await sleep(500);
  });
  await check('Verbes irréguliers', async () => {
    await go('#/vocab/irregular');
    await waitFor('#ans');
    await type('#ans', 'went');
    await click('#go');
    await waitFor('.feedback');
  });
  await check('Lecture : texte, glossaire, questions corrigées', async () => {
    await go('#/reading');
    await waitFor('.auto-grid');
    await shot('14-reading-list');
    await go('#/reading/r_a2_email');
    await waitFor('mark.gloss');
    await click('mark.gloss');
    await waitFor('.popover');
    await shot('15-reading-text');
    await ev(`document.querySelectorAll('.q-block').forEach(b=>{const l=b.querySelector('label.chip'); if(l) l.click(); const t=b.querySelector('textarea'); if(t) t.value='She invites him to visit her in spring.';}); return 1`);
    await click('#qform button[type=submit]');
    await waitFor('.q-result', 8000);
    await shot('16-reading-results');
  });
  await check('Lecture : génération d\'un texte par l\'IA', async () => {
    await go('#/reading');
    await waitFor('#gen');
    await click('#gen');
    await waitFor('#reader', 10000);
  });
  await check('Écoute : dictée corrigée mot à mot', async () => {
    await go('#/listening');
    await waitFor('#gen');
    await shot('17-listening');
    await go('#/listening/dictation');
    await waitFor('#b');
    await click('#b');
    await waitFor('#ans');
    await type('#ans', 'something not quite right');
    await click('#go');
    await waitFor('.diff');
    await shot('18-dictation');
  });
  await check('Écoute : dialogue + questions', async () => {
    await go('#/listening/dialogue/d_a2_cafe');
    await waitFor('#qform');
    await ev(`document.querySelectorAll('.q-block').forEach(b=>{const l=b.querySelector('label.chip'); if(l) l.click();}); return 1`);
    await click('#qform button[type=submit]');
    await waitFor('.q-result');
  });
  await check('Prononciation (page)', async () => {
    await go('#/listening/pronunciation');
    await waitFor('#mic');
    await shot('19-pronunciation');
  });
  await check('Conversation IA : mode professeur, corrections, contexte, bilan', async () => {
    await go('#/chat');
    await waitFor('#start');
    await click('[data-mode="teacher"]');
    await click('[data-persona="native"]');
    await shot('20-chat-setup');
    await click('#start');
    await waitFor('#ta', 10000);
    await waitFor('.msg.model');
    await type('#ta', 'Last summer I goed to Paris with my family.');
    await click('#send');
    await waitFor('.corr-box', 10000);
    const corr = await text('.corr-box');
    if (!corr.includes('went')) throw new Error('correction absente: ' + corr);
    await type('#ta', 'It was really nice.');
    await click('#send');
    await sleep(1500);
    const last = await ev('const m=[...document.querySelectorAll(".msg.model .bubble")]; return m[m.length-1].textContent');
    if (!last.includes('Paris')) throw new Error('contexte perdu: ' + last);
    await shot('21-chat');
    await click('#recap');
    await waitFor('.modal', 10000);
    await shot('22-chat-recap');
    await ev('document.querySelector(".modal [data-close]").click(); return 1');
  });
  await check('Gestion d\'erreur Gemini (service indisponible) dans la conversation', async () => {
    expectAiErrors = true;
    await ev(`return fetch('/api/ai/key',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'EnglishCoach'},body:JSON.stringify({key:'AIzaDOWN_e2e_key_000000000'})}).then(r=>r.json())`);
    await type('#ta', 'Are you still there?');
    await click('#send');
    await waitFor('.chat-err', 12000);
    await shot('23-chat-error');
    await ev(`return fetch('/api/ai/key',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'EnglishCoach'},body:JSON.stringify({key:'AIzaGOOD_e2e_key_0000000000'})}).then(r=>r.json())`);
    await click('[data-retry]');
    await sleep(1500);
    expectAiErrors = false;
    if (await ev('return !!document.querySelector(".chat-err")')) throw new Error('le renvoi a échoué');
  });
  // ---------------------------------------------------------------- Mes cours
  const ANSWERS = `[["(Tom)","Tom's"],["(girls)","girls'"],["Le livre de Paul","Paul's book is lying on the table"],["parents's","My parents' house is big."],["two brothers","My brothers' room is tidy."]]`;
  // Répond à toute la série en cours ; wrongFirst : nombre de premières réponses volontairement fausses (notion n1).
  async function playSeries(wrongFirst = 0, stopSel = '#to-path, .result-hero') {
    let wrong = wrongFirst;
    for (let i = 0; i < 30; i++) {
      if (await ev(`return !!document.querySelector(${JSON.stringify(stopSel)})`)) return;
      await waitFor('#go', 10000);
      const isMcq = await ev('return !!document.querySelector(".option")');
      const p = await text('.ex-prompt .txt');
      const bad = wrong > 0 && (p.includes('(Tom)') || p.includes('Where is'));
      if (bad) wrong -= 1;
      if (isMcq) {
        await ev(`const o=[...document.querySelectorAll('.option')].find(b=>b.dataset.opt===${JSON.stringify(bad ? 'my fathers' : "my father's")}) || document.querySelector('.option'); o.click(); return 1`);
      } else {
        await ev(`const p=${JSON.stringify(p)}; const a=(${ANSWERS}).find(x=>p.includes(x[0])); const e=document.querySelector('#ans'); e.value=${bad ? '"Toms"' : '(a ? a[1] : "Anna\'s cat")'}; return 1`);
        await click('#go');
      }
      await waitFor('.feedback', 10000);
      if (bad && i < 2) await shot('30-lesson-feedback-wrong');
      if (!bad && p.includes('Le livre de Paul')) await shot('31-lesson-feedback-ai-accepted');
      await click('#go');
      await sleep(250);
    }
  }
  await check('Mes cours : import de plusieurs pages (dépôt, tri, formats refusés, image géante)', async () => {
    await go('#/lessons');
    await waitFor('#new');
    await shot('32-lessons-empty');
    await click('#new');
    await waitFor('#drop');
    await ev(`
      window.__t=[]; new MutationObserver(ms=>ms.forEach(m=>m.addedNodes.forEach(n=>window.__t.push(n.textContent))))
        .observe(document.getElementById('toasts'),{childList:true});
      const mk=(w,h,lines)=>new Promise(res=>{const c=document.createElement('canvas');c.width=w;c.height=h;const x=c.getContext('2d');
        x.fillStyle='#fffdf4';x.fillRect(0,0,w,h);x.fillStyle='#1d2433';x.font='bold '+Math.round(w/22)+'px Segoe UI';
        lines.forEach((l,i)=>{x.fillText(l,w*0.07,h*0.1+i*w/14); x.font=Math.round(w/30)+'px Segoe UI';});c.toBlob(res,'image/png');});
      const f1=new File([await mk(1240,1754,['The possessive case',"Tom's bike — my sister's dog","Plural: the girls' room"])],'cours-1.png',{type:'image/png'});
      const f2=new File([await mk(5000,3800,['Page 2 (photo très grande)',"Irregular plural: children's"])],'cours-2.png',{type:'image/png'});
      const f3=new File([await mk(1754,1240,['Page 3 (en paysage)','Exercises 1-3'])],'cours-3.png',{type:'image/png'});
      const huge=new File([new Uint8Array(16*1024*1024)],'enorme.jpg',{type:'image/jpeg'});
      const gif=new File([new Uint8Array(2000)],'anim.gif',{type:'image/gif'});
      const dt=new DataTransfer();[f3,huge,f1,gif,f2].forEach(f=>dt.items.add(f));
      document.querySelector('#drop').dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));
      return 1`);
    for (let i = 0; i < 60 && (await ev('return document.querySelectorAll(".page-thumb").length')) < 3; i++) await sleep(250);
    const toasts = await ev('return window.__t.join(" | ")');
    if (!toasts.includes('trop volumineux')) throw new Error('fichier de 16 Mo non refusé : ' + toasts);
    if (!toasts.includes('format non accepté')) throw new Error('GIF non refusé : ' + toasts);
    const metas = await ev('return [...document.querySelectorAll(".pt-meta")].map(e=>e.textContent)');
    if (metas.length !== 3) throw new Error('pages : ' + metas.length);
    if (!metas[1].includes('2000×1520')) throw new Error('image géante non redimensionnée : ' + metas[1]);
    const names = await ev('return [...document.querySelectorAll(".pt-img img")].map(i=>i.alt)');
    if (names.join() !== 'Page 1,Page 2,Page 3') throw new Error('ordre : ' + names);
    await shot('33-lesson-import');
  });
  await check('Mes cours : réordonner, pivoter (image remplacée), supprimer une page', async () => {
    const ids = await ev('return [...document.querySelectorAll(".page-thumb")].map(t=>t.dataset.pid)');
    await ev('document.querySelector(".page-thumb [data-act=right]").click(); return 1');
    await sleep(700);
    const ids2 = await ev('return [...document.querySelectorAll(".page-thumb")].map(t=>t.dataset.pid)');
    if (ids2[0] !== ids[1] || ids2[1] !== ids[0]) throw new Error('ordre inchangé');
    await ev('document.querySelectorAll(".page-thumb")[2].querySelector("[data-act=rotate]").click(); return 1');
    for (let i = 0; i < 40 && !(await ev('return (document.querySelectorAll(".pt-meta")[2]||{}).textContent?.includes("1240×1754")')); i++) await sleep(200);
    if (!(await ev('return document.querySelectorAll(".pt-meta")[2].textContent.includes("1240×1754")'))) throw new Error('rotation non appliquée');
    await ev('document.querySelectorAll(".page-thumb")[2].querySelector("[data-act=delete]").click(); return 1');
    await waitFor('.modal [data-act=yes]');
    await click('.modal [data-act=yes]');
    await sleep(700);
    if ((await ev('return document.querySelectorAll(".page-thumb").length')) !== 2) throw new Error('page non supprimée');
  });
  await check('Mes cours : Gemini indisponible pendant l\'analyse → message clair, pages conservées', async () => {
    expectAiErrors = true;
    await ev(`return fetch('/api/ai/key',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'EnglishCoach'},body:JSON.stringify({key:'AIzaDOWN_e2e_key_000000000'})}).then(r=>r.json())`);
    await click('#analyse');
    await waitFor('#an-err .alert', 15000);
    await shot('45-lesson-analysis-error');
    if ((await ev('return document.querySelectorAll(".page-thumb").length')) !== 2) throw new Error('pages perdues');
    await ev(`return fetch('/api/ai/key',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'EnglishCoach'},body:JSON.stringify({key:'AIzaGOOD_e2e_key_0000000000'})}).then(r=>r.json())`);
    expectAiErrors = false;
  });
  await check('Mes cours : analyse par Gemini puis vérification du cours détecté', async () => {
    await click('#analyse');
    await waitFor('#validate', 15000);
    await shot('34-lesson-review');
    const t = await ev('return document.body.innerText');
    if (!t.includes('Compléments proposés par Gemini') || !t.includes('absents de votre cours')) throw new Error('compléments non séparés');
    await type('#r-title', 'Le génitif — mon cours');
    await type('#e-text', 'Savoir écrire l\'apostrophe des pluriels');
    await click('#e-add');
    await sleep(200);
    await click('#validate');
    await waitFor('#lvls', 8000);
  });
  await check('Mes cours : objectif, niveau de langue et attentes du professeur', async () => {
    await click('[data-l="B2"]');
    await click('[data-p="exam"]');
    await type('#t-oral', 'Bien apprendre les exceptions');
    await type('#t-scope', 'Contrôle : exercices 1 à 3');
    await ev('const s=document.querySelector("#minutes"); s.value="45"; return 1');
    await shot('35-lesson-goal');
    await click('#make');
    await waitFor('.step-list', 15000);
    await shot('36-lesson-path');
  });
  await check('Mes cours : étape avec erreurs → corrections détaillées et remédiation', async () => {
    await click('[data-run="0"]');
    await waitFor('.rule-card', 15000);
    await shot('37-lesson-step-intro');
    await click('#go');
    await playSeries(2);
    await waitFor('#to-path', 10000);
    const t = await ev('return document.body.innerText');
    if (!/remédiation/i.test(t)) throw new Error('pas de remédiation proposée');
    await shot('38-lesson-step-result');
  });
  await check('Mes cours : reprise après rechargement, parcours puis évaluation finale', async () => {
    await send('Page.reload');
    await sleep(1500);
    await go('#/lessons');
    await waitFor('.lesson-card');
    await shot('39-lessons-library');
    await click('.lesson-card');
    await waitFor('.step-list');
    if (!(await ev('return !!document.querySelector(".step-list li.remedial")'))) throw new Error('remédiation perdue');
    for (let s = 0; s < 8; s++) {
      if (await ev('return !!document.querySelector(".result-hero")')) break;
      await waitFor('[data-run]', 10000);
      await ev('document.querySelector("[data-run]").click(); return 1');
      await waitFor('#go', 15000);
      if (await ev('return /Évaluation finale/.test(document.querySelector(".tag")?.textContent||"")')) await shot('40-lesson-final-intro');
      await click('#go');
      await playSeries(0);
      if (await ev('return !!document.querySelector("#to-path")')) await click('#to-path');
      await sleep(400);
    }
    await waitFor('.result-hero', 10000);
    const verdict = await text('.result-hero h2');
    log.push('   bilan : ' + verdict + ' — ' + (await text('.result-hero .score-big')));
    if ((await ev('return document.querySelectorAll(".crit").length')) < 5) throw new Error('critères absents');
    await shot('41-lesson-result');
    await click('#theme-toggle');
    await sleep(300);
    await shot('43-lesson-result-dark');
    await click('.stepper [data-go="review"]');
    await waitFor('#validate');
    await sleep(300);
    await shot('44-lesson-review-dark');
    await click('#theme-toggle');
  });
  await check('Mes cours : suppression d\'une leçon', async () => {
    await go('#/lessons');
    await waitFor('[data-del]');
    await click('[data-del]');
    await waitFor('.modal [data-act=yes]');
    await click('.modal [data-act=yes]');
    await sleep(800);
    if (await ev('return document.querySelectorAll(".lesson-card").length')) throw new Error('leçon toujours présente');
  });

  await check('Parcours personnalisé', async () => {
    await go('#/path');
    await waitFor('.path-node');
    await shot('24-path');
  });
  await check('Statistiques (données réelles)', async () => {
    await go('#/stats');
    await waitFor('.chart svg');
    const ex = await ev('return document.querySelectorAll(".tile .value")[2].textContent');
    log.push('   exercices comptés : ' + ex);
    if (+ex < 10) throw new Error('statistiques incohérentes');
    await shot('25-stats');
  });
  await check('Thème sombre', async () => {
    await click('#theme-toggle');
    await go('#/dashboard');
    await waitFor('.tasks');
    await sleep(300);
    await shot('26-dashboard-dark');
    await go('#/chat');
    await waitFor('.chat-item');
    await sleep(500);
    await ev('document.querySelector(".chat-item").click(); return 1');
    await sleep(800);
    await shot('27-chat-dark');
    await click('#theme-toggle');
  });
  await check('Affichage mobile (390 px)', async () => {
    await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
    await go('#/dashboard');
    await waitFor('.tasks');
    await sleep(400);
    await shot('28-mobile-dashboard');
    await click('#menu-btn');
    await sleep(400);
    await shot('29-mobile-menu');
    await go('#/lessons');
    await waitFor('#new');
    await click('#new');
    await waitFor('#drop');
    await sleep(300);
    await shot('42-mobile-lesson-import');
    await send('Emulation.setDeviceMetricsOverride', { width: 1366, height: 900, deviceScaleFactor: 1, mobile: false });
  });
  await check('Persistance : rechargement de la page', async () => {
    await send('Page.reload');
    await sleep(1500);
    await go('#/vocab/deck');
    await waitFor('#list tr');
    const n = await ev('return document.querySelectorAll("#list tr").length');
    if (n < 3) throw new Error('cartes perdues');
  });
} catch (e) {
  problems.push('FATAL: ' + e.stack);
} finally {
  console.log(log.join('\n'));
  console.log('\n' + (problems.length ? 'PROBLÈMES :\n' + problems.join('\n') : 'Aucune erreur JavaScript ni étape échouée.'));
  try { ws && ws.close(); } catch { /* */ }
  edge.kill();
  process.exit(problems.length ? 1 : 0);
}
