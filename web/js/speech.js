// Voix (synthèse) et reconnaissance vocale natives du navigateur (aucune bibliothèque).
// Edge fournit des voix « Natural » en ligne de très bonne qualité ; la reconnaissance
// vocale d'Edge/Chrome passe par un service en ligne du navigateur.

const synth = window.speechSynthesis;
let voices = [];
let prefs = { voice: '', accent: 'en-US', rate: 0.95 };

export const ttsSupported = !!synth && typeof SpeechSynthesisUtterance !== 'undefined';
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
export const sttSupported = !!SR;

function loadVoices() {
  if (!ttsSupported) return [];
  voices = synth.getVoices().filter((v) => /^en[-_]/i.test(v.lang));
  return voices;
}
export const voicesReady = new Promise((resolve) => {
  if (!ttsSupported) return resolve([]);
  if (loadVoices().length) return resolve(voices);
  synth.addEventListener('voiceschanged', () => resolve(loadVoices()), { once: true });
  setTimeout(() => resolve(loadVoices()), 2500);
});
export function englishVoices() { return loadVoices().slice().sort((a, b) => score(b) - score(a)); }
export function setSpeechPrefs(p) { prefs = { ...prefs, ...p }; }

const FEMALE = /(aria|jenny|sonia|libby|zira|emma|ava|michelle|ana|natasha|clara|hazel|susan|samantha|karen|moira|tessa|serena|female|maisie|nancy|sara|jane|amber|ashley|cora|elizabeth|monica)/i;
const MALE = /(guy|ryan|davis|andrew|christopher|eric|brian|david|mark|thomas|george|daniel|william|roger|steffan|tony|jason|male|alfie|elliot|noah|oliver|ethan|james)/i;

function score(v) {
  let s = 0;
  if (/natural/i.test(v.name)) s += 10;
  if (/online/i.test(v.name)) s += 3;
  if (v.lang.replace('_', '-').toLowerCase() === prefs.accent.toLowerCase()) s += 5;
  if (/google/i.test(v.name)) s += 2;
  return s;
}
function pickVoice(gender) {
  const list = loadVoices();
  if (!list.length) return null;
  if (!gender && prefs.voice) {
    const v = list.find((x) => x.name === prefs.voice);
    if (v) return v;
  }
  let pool = list;
  if (gender) {
    const rx = gender === 'male' ? MALE : FEMALE;
    const g = list.filter((v) => rx.test(v.name));
    if (g.length) pool = g;
  }
  return pool.slice().sort((a, b) => score(b) - score(a))[0];
}

let current = null;
/** Lit un texte ; renvoie une promesse résolue à la fin de la lecture. */
export function speak(text, { rate, gender, voiceName } = {}) {
  if (!ttsSupported || !text) return Promise.resolve(false);
  synth.cancel();
  return new Promise((resolve) => {
    const u = new SpeechSynthesisUtterance(text);
    const v = voiceName ? loadVoices().find((x) => x.name === voiceName) : pickVoice(gender);
    if (v) { u.voice = v; u.lang = v.lang; } else { u.lang = prefs.accent || 'en-US'; }
    u.rate = rate || prefs.rate || 0.95;
    u.onend = () => { current = null; resolve(true); };
    u.onerror = () => { current = null; resolve(false); };
    current = u;
    synth.speak(u);
    window.dispatchEvent(new Event('user-activity'));
  });
}
export function stopSpeaking() { if (ttsSupported) synth.cancel(); current = null; }
export const isSpeaking = () => ttsSupported && synth.speaking;

/** Reconnaissance vocale (anglais). onInterim(texte) reçoit la transcription en cours. */
export function listen({ lang = 'en-US', onInterim, maxMs = 15000 } = {}) {
  if (!sttSupported) return { promise: Promise.reject(new Error('unsupported')), stop() {} };
  const rec = new SR();
  rec.lang = lang;
  rec.interimResults = true;
  rec.maxAlternatives = 4;
  rec.continuous = false;
  let finalText = '';
  let alternatives = [];
  let timer;
  const promise = new Promise((resolve, reject) => {
    rec.onresult = (e) => {
      let interim = '';
      finalText = '';
      alternatives = [];
      for (let i = 0; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) {
          finalText += r[0].transcript;
          for (let k = 1; k < r.length; k++) alternatives.push(r[k].transcript);
        } else interim += r[0].transcript;
      }
      onInterim && onInterim((finalText + ' ' + interim).trim());
    };
    rec.onerror = (e) => {
      clearTimeout(timer);
      const msg = {
        'not-allowed': "Accès au micro refusé. Autorisez le micro pour cette application (icône à gauche de l'adresse ou paramètres du navigateur).",
        'service-not-allowed': "La reconnaissance vocale n'est pas autorisée dans ce navigateur.",
        'no-speech': "Aucune parole détectée. Rapprochez-vous du micro et réessayez.",
        'audio-capture': 'Aucun micro détecté.',
        network: 'La reconnaissance vocale nécessite une connexion Internet.',
        aborted: 'Écoute interrompue.',
      }[e.error] || 'Erreur de reconnaissance vocale (' + e.error + ').';
      reject(new Error(msg));
    };
    rec.onend = () => { clearTimeout(timer); resolve({ transcript: finalText.trim(), alternatives }); };
  });
  try { rec.start(); } catch (e) { /* déjà démarré */ }
  timer = setTimeout(() => { try { rec.stop(); } catch { /* */ } }, maxMs);
  window.dispatchEvent(new Event('user-activity'));
  return { promise, stop: () => { try { rec.stop(); } catch { /* */ } } };
}

/** Comparaison mot à mot (même algorithme que le serveur), pour un affichage instantané. */
export function norm(s) {
  return (s || '').toLowerCase().replace(/[’‘`]/g, "'").replace(/[.,!?;:"()«»…]/g, ' ').replace(/\s+/g, ' ').trim();
}
