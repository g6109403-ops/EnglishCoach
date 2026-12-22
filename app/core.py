"""Logique métier de l'application (indépendante du serveur HTTP, donc testable)."""
import json
import os
import random
import statistics
import time
import uuid
from datetime import date, datetime, timedelta, timezone

from . import evaluate, prompts, srs
from .config import CONTENT_DIR, VERSION, Config
from .db import Database, daily_backup, today, utc_now
from .gemini import BASE_URL, GeminiClient, GeminiError

LEVELS = prompts.LEVELS

DEFAULT_SETTINGS = {
    "name": "",
    "level": None,
    "onboarded": False,
    "theme": "auto",
    "daily_minutes": 15,
    "weekly_days": 5,
    "new_words_per_day": 10,
    "voice": "",
    "accent": "en-US",
    "speech_rate": 0.95,
    "chat_mode": "natural",
    "chat_persona": "kind",
}

CURRICULUM = {
    "A1": {"grammar": ["present_simple", "present_continuous", "articles_prepositions"], "vocab": ["daily", "expressions"]},
    "A2": {"grammar": ["past_simple", "past_continuous", "future_simple", "going_to", "comparatives", "articles_prepositions"],
           "vocab": ["daily", "travel", "sport"]},
    "B1": {"grammar": ["present_perfect", "past_perfect", "conditionals", "passive", "modals", "phrasal_verbs"],
           "vocab": ["travel", "work_study", "computing", "science_tech"]},
    "B2": {"grammar": ["reported_speech", "conditionals", "passive", "present_perfect", "modals", "phrasal_verbs"],
           "vocab": ["work_study", "academic", "science_tech", "expressions"]},
    "C1": {"grammar": ["conditionals", "reported_speech", "passive", "modals", "past_perfect", "phrasal_verbs"],
           "vocab": ["academic", "expressions", "science_tech"]},
    "C2": {"grammar": ["conditionals", "reported_speech", "passive", "modals", "phrasal_verbs", "present_perfect"],
           "vocab": ["academic", "expressions"]},
}

CHAT_TOPICS = [
    "Free conversation (any subject)", "Daily life and routines", "Travel and holidays", "Food and cooking",
    "Sport and fitness", "Technology and the internet", "Science and discoveries", "Current affairs and society",
    "Work, studies and careers", "Films, series and books", "Music and art", "Nature and the environment",
    "Job interview simulation", "At the restaurant (role-play)", "At the airport / hotel (role-play)",
    "Debate: defend your opinion",
]

XP = {"correct": 10, "wrong": 2, "review": 2, "review_good": 1, "chat": 5, "reading": 5, "listening": 5}


class ApiError(Exception):
    def __init__(self, status, message, code="error"):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


def _load(name):
    with open(os.path.join(CONTENT_DIR, name), "r", encoding="utf-8") as f:
        return json.load(f)


def _lvl_idx(level):
    return LEVELS.index(level) if level in LEVELS else 2


def _today_start_utc():
    """Minuit (heure locale) exprimé en ISO UTC, pour comparer avec les horodatages stockés."""
    local_midnight = datetime.combine(date.today(), datetime.min.time()).astimezone()
    return srs.iso(local_midnight)


class Coach:
    def __init__(self, data_dir, gemini_base_url=None, backup=True):
        self.data_dir = data_dir
        self.config = Config(data_dir)
        self.db = Database(os.path.join(data_dir, "data.db"))
        self.models_cache = None
        self.ai = GeminiClient(self.config.api_key, self.config.model, base_url=gemini_base_url or BASE_URL,
                               available_provider=lambda: [m["name"] for m in self.models_cache or []])
        if backup:
            try:
                daily_backup(self.db, os.path.join(data_dir, "backups"))
            except Exception:
                pass
        self._load_content()
        from .lessons import LessonService
        self.lessons = LessonService(self)

    # ================================================================ contenu
    def _load_content(self):
        g = _load("grammar.json")
        self.topics = {t["id"]: t for t in g["topics"]}
        self.topic_order = [t["id"] for t in g["topics"]]
        v = _load("vocab.json")
        self.vocab_cats = {c["id"]: c for c in v["categories"]}
        self.irregular = v["irregular_verbs"]
        self.bank = {}
        for c in v["categories"]:
            for i, w in enumerate(c["words"]):
                bid = f"v:{c['id']}:{i}"
                self.bank[bid] = {"bank_id": bid, "word": w[0], "ipa": w[1], "pos": w[2], "translation": w[3],
                                  "example": w[4], "level": w[5], "synonyms": w[6], "category": c["id"]}
        for i, iv in enumerate(self.irregular):
            bid = f"vi:{i}"
            self.bank[bid] = {"bank_id": bid, "word": f"{iv[0]} – {iv[1]} – {iv[2]}", "ipa": "", "pos": "verbe irrégulier",
                              "translation": iv[3], "example": "", "level": "A2", "synonyms": [], "category": "irregular_verbs"}
        p = _load("placement.json")
        self.placement = {it["id"]: it for it in p["items"]}
        r = _load("reading.json")
        self.texts = {t["id"]: t for t in r["texts"]}
        lst = _load("listening.json")
        self.dictations = lst["dictations"]
        self.pron = lst["pronunciation"]
        self.dialogues = {d["id"]: d for d in lst["dialogues"]}

    # ================================================================ réglages / état
    def settings(self):
        s = dict(DEFAULT_SETTINGS)
        s.update(self.db.all_settings())
        return s

    def update_settings(self, data):
        allowed = set(DEFAULT_SETTINGS.keys())
        for k, v in (data or {}).items():
            if k not in allowed:
                continue
            if k == "level":
                if v not in LEVELS:
                    raise ApiError(400, "Niveau invalide")
                if self.settings().get("level") != v:
                    self.db.ex("INSERT INTO level_history(ts, day, level, reason) VALUES(?,?,?,?)",
                               (utc_now(), today(), v, "manuel"))
            if k in ("daily_minutes", "weekly_days", "new_words_per_day"):
                v = int(v)
            if k == "speech_rate":
                v = float(v)
            self.db.set_setting(k, v)
        return self.settings()

    def ai_status(self):
        return {
            "configured": bool(self.config.api_key()),
            "source": self.config.api_key_source(),
            "masked": self.config.masked_key(),
            "model": self.config.model(),
            "last_error": self.ai.last_error,
            "last_ok": self.ai.last_ok,
            "last_model": self.ai.last_model,  # peut différer de "model" si bascule automatique
        }

    def state(self):
        s = self.settings()
        return {
            "version": VERSION,
            "settings": s,
            "ai": self.ai_status(),
            "streak": self.streak(),
            "today": self.today_summary(s),
            "due_cards": self.due_count(),
            "topics": [{"id": t, "title": self.topics[t]["title"]} for t in self.topic_order],
            "chat_topics": CHAT_TOPICS,
            "personas": {k: {"name": v["name"], "label": v["label"]} for k, v in prompts.PERSONAS.items()},
            "formats": {k: v[0] for k, v in prompts.FORMATS.items()},
        }

    # ================================================================ IA : configuration
    def _require_ai(self):
        if not self.config.api_key():
            raise GeminiError("no_key")

    def set_api_key(self, key):
        key = (key or "").strip()
        if key and (len(key) < 20 or " " in key):
            raise ApiError(400, "Cette clé ne ressemble pas à une clé API Gemini (une longue suite de caractères sans espace, par ex. « AIza… » ou « AQ.… »).")
        self.config.set_api_key(key)
        self.models_cache = None
        self.ai.last_error = None
        if not key:
            return {"ok": True, "ai": self.ai_status()}
        try:
            models = self.ai.check()
            self.models_cache = models
            self._ensure_model(models)
            return {"ok": True, "ai": self.ai_status(), "models": models}
        except GeminiError as e:
            return {"ok": False, "error": e.to_dict(), "ai": self.ai_status()}

    def _ensure_model(self, models):
        names = {m["name"] for m in models}
        cur = self.config.model()
        if cur in names or not names:
            return
        for pref in ("gemini-flash-latest", "gemini-2.5-flash", "gemini-flash-lite-latest"):
            if pref in names:
                self.config.set("model", pref)
                return
        flash = sorted(n for n in names if "flash" in n and "preview" not in n and "exp" not in n)
        self.config.set("model", flash[-1] if flash else sorted(names)[-1])

    def list_models(self, refresh=False):
        self._require_ai()
        if refresh or not self.models_cache:
            self.models_cache = self.ai.list_models()
        return {"models": self.models_cache, "current": self.config.model()}

    def set_model(self, model):
        model = (model or "").strip()
        if not model or "/" in model or len(model) > 80:
            raise ApiError(400, "Modèle invalide")
        self.config.set("model", model)
        return self.ai_status()

    def test_ai(self):
        t0 = time.time()
        text = self.ai.generate("Reply with exactly: OK", "Say OK.", temperature=0, max_tokens=20)
        return {"ok": True, "reply": text.strip()[:40], "latency_ms": int((time.time() - t0) * 1000),
                "model": self.config.model()}

    # ================================================================ activité / sessions
    def heartbeat(self, active_seconds):
        sec = max(0, min(int(active_seconds or 0), 60))
        if sec:
            self.db.add_activity(seconds=sec)
        return {"ok": True}

    def _xp(self, n):
        if n:
            self.db.add_activity(xp=n)

    def start_session(self, kind, title):
        sid = self.db.ex("INSERT INTO sessions(kind, title, started, ended, day) VALUES(?,?,?,?,?)",
                         (kind, (title or "")[:120], utc_now(), utc_now(), today()))
        return {"id": sid}

    def _bump_session(self, session_id, correct, xp):
        if not session_id:
            return
        self.db.ex("UPDATE sessions SET total=total+1, correct=correct+?, xp=xp+?, ended=? WHERE id=?",
                   (1 if correct else 0, xp, utc_now(), session_id))

    # ================================================================ exercices
    def _public(self, item_id, it, topic, level, kind="grammar"):
        opts = list(it.get("options") or [])
        if it.get("format") == "mcq" and opts:
            random.shuffle(opts)
        fmt = it.get("format", "gap")
        return {
            "id": item_id, "kind": kind, "format": fmt,
            "format_label": prompts.FORMATS.get(fmt, (fmt,))[0] if fmt in prompts.FORMATS else it.get("format_label", fmt),
            "instruction": it.get("instruction", ""), "prompt": it.get("prompt", ""), "options": opts,
            "topic": topic, "topic_title": self.topics[topic]["title"] if topic in self.topics else it.get("topic_title", ""),
            "level": level, "open": fmt in prompts.OPEN_FORMATS,
        }

    def resolve_item(self, item_id):
        """Renvoie (item complet, kind, topic, level) ou lève ApiError."""
        try:
            if item_id.startswith("g:"):
                _, topic, idx = item_id.split(":")
                t = self.topics[topic]
                return t["exercises"][int(idx)], "grammar", topic, t["level"]
            if item_id.startswith("iv:"):
                _, idx, form = item_id.split(":")
                base, past, pp, fr = self.irregular[int(idx)]
                target = past if form == "past" else pp
                label = "le prétérit" if form == "past" else "le participe passé"
                variants = [x.strip() for x in target.split("/")]
                return {
                    "format": "gap", "instruction": f"Donnez {label} du verbe irrégulier.",
                    "prompt": f"to {base} ({fr}) → ____", "answer": variants[0],
                    "accepted_answers": variants[1:] + ([target, " ".join(variants)] if len(variants) > 1 else []),
                    "explanation_fr": f"{base} – {past} – {pp} ({fr}).",
                    "extra_example": "",
                }, "vocab", "irregular_verbs", "A2"
            if item_id.startswith("ai:"):
                row = self.db.get_item(item_id)
                if row:
                    return row["payload"], row["kind"], row["topic"], row["level"]
        except (KeyError, IndexError, ValueError):
            pass
        raise ApiError(404, "Exercice introuvable")

    def grammar_topics(self):
        level = self.settings().get("level") or "B1"
        cur = set(CURRICULUM.get(level, {}).get("grammar", []))
        out = []
        for tid in self.topic_order:
            t = self.topics[tid]
            m = self.topic_mastery(tid)
            out.append({"id": tid, "title": t["title"], "fr": t["fr"], "level": t["level"],
                        "mastery": m["mastery"], "attempts": m["attempts"], "in_level": tid in cur,
                        "builtin": len(t["exercises"])})
        return {"topics": out, "level": level}

    def grammar_topic(self, tid):
        t = self.topics.get(tid)
        if not t:
            raise ApiError(404, "Thème inconnu")
        m = self.topic_mastery(tid)
        mistakes = self.db.q("SELECT prompt, user_answer, expected, ts FROM attempts WHERE topic=? AND correct=0 "
                             "AND reviewed=0 ORDER BY id DESC LIMIT 5", (tid,))
        return {"id": tid, "title": t["title"], "fr": t["fr"], "level": t["level"], "rule": t["rule"],
                "mastery": m["mastery"], "attempts": m["attempts"], "builtin": len(t["exercises"]),
                "mistakes": mistakes}

    def builtin_exercises(self, tid, count=8):
        t = self.topics.get(tid)
        if not t:
            raise ApiError(404, "Thème inconnu")
        ids = [f"g:{tid}:{i}" for i in range(len(t["exercises"]))]
        stats = {r["item_id"]: r for r in self.db.q(
            "SELECT item_id, COUNT(*) n, SUM(correct) c FROM attempts WHERE topic=? GROUP BY item_id", (tid,))}

        def prio(i):
            s = stats.get(i)
            if not s:
                return (0, random.random())
            return (1 if s["c"] < s["n"] else 2, random.random())
        ids.sort(key=prio)
        chosen = ids[:count]
        random.shuffle(chosen)
        return {"items": [self._public(i, *self.resolve_item(i)[0:1], tid, t["level"]) for i in chosen]}

    def irregular_quiz(self, count=10):
        idxs = list(range(len(self.irregular)))
        random.shuffle(idxs)
        items = []
        for i in idxs[:count]:
            iid = f"iv:{i}:{random.choice(['past', 'pp'])}"
            it, _, _, _ = self.resolve_item(iid)
            pub = self._public(iid, it, "irregular_verbs", "A2", kind="vocab")
            pub["topic_title"] = "Verbes irréguliers"
            pub["format_label"] = "Verbes irréguliers"
            items.append(pub)
        return {"items": items}

    def generate_exercises(self, tid, formats=None, count=6, level=None):
        self._require_ai()
        t = self.topics.get(tid)
        if not t:
            raise ApiError(404, "Thème inconnu")
        level = level if level in LEVELS else (self.settings().get("level") or t["level"])
        formats = [f for f in (formats or []) if f in prompts.FORMATS] or ["gap", "mcq", "correct", "translate_fr_en",
                                                                             "build", "rephrase"]
        count = max(3, min(int(count or 6), 12))
        seen = [r["prompt"] for r in self.db.q(
            "SELECT DISTINCT prompt FROM attempts WHERE topic=? ORDER BY id DESC LIMIT 40", (tid,)) if r["prompt"]]
        data = self.ai.generate_json(
            "You are an expert ESL teacher and exam writer for French-speaking learners.",
            prompts.exercises_prompt(t["title"], t["scope"], level, formats, count, seen),
            prompts.EXERCISES_SCHEMA, temperature=0.9)
        items = []
        for ex in (data.get("exercises") or [])[:count]:
            ex = self._clean_exercise(ex)
            if not ex:
                continue
            iid = "ai:" + uuid.uuid4().hex[:12]
            self.db.save_item(iid, "grammar", tid, ex["format"], level, "ai", ex)
            items.append(self._public(iid, ex, tid, level))
        if not items:
            raise GeminiError("bad_response", "no valid exercise")
        return {"items": items}

    @staticmethod
    def _clean_exercise(ex):
        if not isinstance(ex, dict):
            return None
        fmt = ex.get("format")
        if fmt not in prompts.FORMATS:
            return None
        ex["answer"] = str(ex.get("answer") or "").strip()
        ex["prompt"] = str(ex.get("prompt") or "").strip()
        if not ex["answer"] or not ex["prompt"]:
            return None
        ex["options"] = [str(o) for o in (ex.get("options") or []) if str(o).strip()]
        ex["accepted_answers"] = [str(a) for a in (ex.get("accepted_answers") or []) if str(a).strip()]
        if fmt == "mcq":
            if len(ex["options"]) < 2:
                return None
            norm = [evaluate.basic_norm(o) for o in ex["options"]]
            if evaluate.basic_norm(ex["answer"]) not in norm:
                ex["options"].append(ex["answer"])
            ex["options"] = list(dict.fromkeys(ex["options"]))
        else:
            ex["options"] = []
        return ex

    def check_answer(self, item_id, answer, session_id=None):
        it, kind, topic, level = self.resolve_item(item_id)
        answer = (answer or "").strip()[:500]
        result = evaluate.check_local(it, answer)
        method = "local"
        feedback = ""
        corrected = ""
        ai_error = None
        if result is None:
            if self.config.api_key():
                try:
                    ev = self.ai.generate_json("You are a fair, precise English teacher.", prompts.eval_prompt(it, answer),
                                               prompts.EVAL_SCHEMA, temperature=0.1, max_tokens=1024)
                    result = bool(ev.get("correct"))
                    feedback = str(ev.get("feedback_fr") or "")
                    corrected = str(ev.get("corrected_answer") or "")
                    method = "ai"
                except GeminiError as e:
                    ai_error = e.to_dict()
            if result is None:
                result = False
                method = "uncertain"
        xp = XP["correct"] if result else XP["wrong"]
        aid = self.db.ex(
            "INSERT INTO attempts(item_id, kind, topic, level, format, correct, score, user_answer, expected, prompt, "
            "feedback, ts, day, session_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (item_id, kind, topic, level, it.get("format"), 1 if result else 0, 1.0 if result else 0.0, answer,
             it.get("answer"), it.get("prompt"), feedback, utc_now(), today(), session_id))
        if result:
            self.db.ex("UPDATE attempts SET reviewed=1 WHERE item_id=? AND correct=0", (item_id,))
        self._xp(xp)
        self._bump_session(session_id, result, xp)
        return {
            "attempt_id": aid, "correct": bool(result), "method": method, "answer": it.get("answer"),
            "accepted": it.get("accepted_answers") or [], "explanation_fr": it.get("explanation_fr", ""),
            "extra_example": it.get("extra_example", ""), "feedback_fr": feedback, "corrected_answer": corrected,
            "ai_error": ai_error, "xp": xp,
        }

    def override_attempt(self, attempt_id):
        a = self.db.one("SELECT * FROM attempts WHERE id=?", (attempt_id,))
        if not a:
            raise ApiError(404, "Tentative introuvable")
        if not a["correct"]:
            self.db.ex("UPDATE attempts SET correct=1, score=1, feedback=? WHERE id=?",
                       ("Validée par l'apprenant", attempt_id))
            self.db.ex("UPDATE attempts SET reviewed=1 WHERE item_id=? AND correct=0", (a["item_id"],))
            self._xp(XP["correct"] - XP["wrong"])
            if a["session_id"]:
                self.db.ex("UPDATE sessions SET correct=correct+1 WHERE id=?", (a["session_id"],))
        return {"ok": True}

    def mistakes(self):
        ex = self.db.q("SELECT a.id, a.item_id, a.topic, a.prompt, a.user_answer, a.expected, a.ts FROM attempts a "
                       "WHERE a.correct=0 AND a.reviewed=0 AND a.kind IN ('grammar','vocab') "
                       "AND a.id IN (SELECT MAX(id) FROM attempts WHERE correct=0 GROUP BY item_id) "
                       "ORDER BY a.id DESC LIMIT 100")
        for e in ex:
            e["topic_title"] = self.topics[e["topic"]]["title"] if e["topic"] in self.topics else (
                "Verbes irréguliers" if e["topic"] == "irregular_verbs" else e["topic"])
        conv = []
        rows = self.db.q("SELECT m.meta, m.ts, s.title FROM chat_messages m JOIN chat_sessions s ON s.id=m.session_id "
                         "WHERE m.role='user' AND m.meta IS NOT NULL ORDER BY m.id DESC LIMIT 60")
        for r in rows:
            try:
                meta = json.loads(r["meta"])
            except ValueError:
                continue
            for c in meta.get("corrections") or []:
                conv.append({"original": c.get("original"), "corrected": c.get("corrected"),
                             "explanation_fr": c.get("explanation_fr"), "category": c.get("category"),
                             "session": r["title"], "ts": r["ts"]})
        return {"exercises": ex, "conversation": conv[:80]}

    def mistakes_practice(self, count=10):
        rows = self.mistakes()["exercises"][:count]
        items = []
        for r in rows:
            try:
                it, kind, topic, level = self.resolve_item(r["item_id"])
            except ApiError:
                continue
            items.append(self._public(r["item_id"], it, topic, level, kind=kind))
        return {"items": items}

    # ================================================================ maîtrise / progression
    def topic_mastery(self, tid):
        rows = self.db.q("SELECT correct FROM attempts WHERE topic=? AND kind IN ('grammar','vocab') "
                         "ORDER BY id DESC LIMIT 20", (tid,))
        if not rows:
            return {"mastery": None, "attempts": 0}
        num = den = 0.0
        for i, r in enumerate(rows):
            w = 0.9 ** i
            num += w * r["correct"]
            den += w
        total = self.db.scalar("SELECT COUNT(*) FROM attempts WHERE topic=?", (tid,))
        # Prudence tant qu'il y a peu de données : on tire vers 0,5.
        n = len(rows)
        raw = num / den
        mastery = (raw * n + 0.5 * 2) / (n + 2)
        return {"mastery": round(mastery, 3), "attempts": total}

    def streak(self):
        days = {r["day"] for r in self.db.q("SELECT day FROM activity WHERE seconds>=60 OR xp>0")}
        d = date.today()
        if d.isoformat() not in days:
            d -= timedelta(days=1)
        n = 0
        while d.isoformat() in days:
            n += 1
            d -= timedelta(days=1)
        best = 0
        run = 0
        prev = None
        for day in sorted(days):
            cur = date.fromisoformat(day)
            run = run + 1 if prev and (cur - prev).days == 1 else 1
            best = max(best, run)
            prev = cur
        return {"current": n, "best": best, "today_done": date.today().isoformat() in days}

    def today_summary(self, s=None):
        s = s or self.settings()
        a = self.db.one("SELECT seconds, xp FROM activity WHERE day=?", (today(),)) or {"seconds": 0, "xp": 0}
        goal = int(s.get("daily_minutes") or 15)
        start = date.today() - timedelta(days=date.today().weekday())
        week_rows = self.db.q("SELECT day, seconds, xp FROM activity WHERE day>=?", (start.isoformat(),))
        active_days = sum(1 for r in week_rows if r["seconds"] >= goal * 60 * 0.5 or r["xp"] >= 50)
        week_minutes = sum(r["seconds"] for r in week_rows) // 60
        week_ex = self.db.scalar("SELECT COUNT(*) FROM attempts WHERE day>=?", (start.isoformat(),))
        return {"seconds": a["seconds"], "minutes": a["seconds"] // 60, "xp": a["xp"], "goal_minutes": goal,
                "goal_done": a["seconds"] >= goal * 60, "week_active_days": active_days,
                "week_goal_days": int(s.get("weekly_days") or 5), "week_minutes": week_minutes,
                "week_exercises": week_ex}

    def level_estimate(self):
        s = self.settings()
        level = s.get("level") or "B1"
        idx = _lvl_idx(level)
        since = (date.today() - timedelta(days=30)).isoformat()
        rows = self.db.q("SELECT level, correct FROM attempts WHERE day>=? AND kind IN ('grammar','reading','listening')",
                         (since,))
        same = [r["correct"] for r in rows if r["level"] == level]
        acc_same = sum(same) / len(same) if same else None
        chat = [json.loads(r["meta"]).get("level_estimate") for r in self.db.q(
            "SELECT meta FROM chat_messages WHERE role='user' AND meta IS NOT NULL ORDER BY id DESC LIMIT 20")]
        chat = [_lvl_idx(c) for c in chat if c in LEVELS]
        chat_level = LEVELS[int(round(statistics.median(chat)))] if len(chat) >= 5 else None
        suggestion = None
        reasons = []
        if acc_same is not None and len(same) >= 20:
            reasons.append(f"{round(acc_same * 100)} % de réussite sur {len(same)} exercices de niveau {level} (30 j)")
            if acc_same >= 0.85 and idx < 5:
                suggestion = "up"
            elif acc_same <= 0.5 and idx > 0:
                suggestion = "down"
        if chat_level:
            reasons.append(f"niveau observé en conversation : {chat_level}")
        path = self.path_progress(level)
        if path["progress"] >= 0.8 and idx < 5 and suggestion is None:
            suggestion = "up"
            reasons.append(f"parcours {level} validé à {round(path['progress'] * 100)} %")
        estimate = level
        if suggestion == "up":
            estimate = LEVELS[min(5, idx + 1)]
        elif suggestion == "down":
            estimate = LEVELS[max(0, idx - 1)]
        elif chat_level:
            estimate = chat_level
        return {"level": level, "estimate": estimate, "suggestion": suggestion, "reasons": reasons,
                "chat_level": chat_level, "accuracy_at_level": acc_same, "n_at_level": len(same)}

    def _cards_learned(self, category=None):
        sql = "SELECT COUNT(*) FROM cards WHERE interval>=4"
        args = ()
        if category:
            sql += " AND category=?"
            args = (category,)
        return self.db.scalar(sql, args)

    def path_progress(self, level=None):
        level = level or self.settings().get("level") or "B1"
        cur = CURRICULUM.get(level, CURRICULUM["B1"])
        nodes = []
        for tid in cur["grammar"]:
            m = self.topic_mastery(tid)
            done = bool(m["mastery"] is not None and m["mastery"] >= 0.8 and m["attempts"] >= 8)
            nodes.append({"type": "grammar", "id": tid, "title": self.topics[tid]["title"], "done": done,
                          "progress": min(1.0, (m["mastery"] or 0) / 0.8) if m["attempts"] else 0,
                          "detail": f"maîtrise {round((m['mastery'] or 0) * 100)} % · {m['attempts']} essais",
                          "link": f"#/grammar/{tid}"})
        for cid in cur["vocab"]:
            learned = self._cards_learned(cid)
            nodes.append({"type": "vocab", "id": cid, "title": "Vocabulaire : " + self.vocab_cats[cid]["label"],
                          "done": learned >= 10, "progress": min(1.0, learned / 10),
                          "detail": f"{learned}/10 mots retenus", "link": f"#/vocab/discover/{cid}"})
        texts = self.db.q("SELECT item_id, AVG(correct) acc FROM attempts WHERE kind='reading' AND level=? GROUP BY item_id",
                          (level,))
        good = sum(1 for t in texts if t["acc"] >= 0.7)
        nodes.append({"type": "reading", "id": "reading", "title": f"Lecture {level}", "done": good >= 2,
                      "progress": min(1.0, good / 2), "detail": f"{good}/2 textes réussis (≥ 70 %)", "link": "#/reading"})
        lis = self.db.q("SELECT score FROM attempts WHERE kind='listening' AND level=? ORDER BY id DESC LIMIT 20", (level,))
        lis_ok = sum(1 for r in lis if (r["score"] or 0) >= 0.7)
        nodes.append({"type": "listening", "id": "listening", "title": f"Écoute {level}", "done": lis_ok >= 10,
                      "progress": min(1.0, lis_ok / 10), "detail": f"{lis_ok}/10 exercices d'écoute réussis",
                      "link": "#/listening"})
        conv = self.db.scalar("SELECT COUNT(*) FROM (SELECT session_id FROM chat_messages WHERE role='user' "
                              "GROUP BY session_id HAVING COUNT(*)>=8)")
        nodes.append({"type": "chat", "id": "chat", "title": "Conversations", "done": conv >= 3,
                      "progress": min(1.0, conv / 3), "detail": f"{conv}/3 conversations d'au moins 8 messages",
                      "link": "#/chat"})
        progress = sum(n["progress"] for n in nodes) / len(nodes)
        return {"level": level, "nodes": nodes, "progress": round(progress, 3),
                "done": sum(1 for n in nodes if n["done"]), "total": len(nodes)}

    def weak_points(self, limit=4):
        out = []
        for tid in self.topic_order:
            m = self.topic_mastery(tid)
            if m["attempts"] >= 3 and m["mastery"] is not None and m["mastery"] < 0.7:
                out.append({"id": tid, "title": self.topics[tid]["title"], "mastery": m["mastery"]})
        out.sort(key=lambda x: x["mastery"])
        return out[:limit]

    def strong_points(self, limit=4):
        out = []
        for tid in self.topic_order:
            m = self.topic_mastery(tid)
            if m["attempts"] >= 5 and m["mastery"] is not None and m["mastery"] >= 0.8:
                out.append({"id": tid, "title": self.topics[tid]["title"], "mastery": m["mastery"]})
        out.sort(key=lambda x: -x["mastery"])
        return out[:limit]

    def daily_plan(self):
        s = self.settings()
        level = s.get("level") or "B1"
        tasks = []
        td = today()
        # 1. Vocabulaire
        due = self.due_count()
        reviewed = self.db.scalar("SELECT COUNT(*) FROM reviews WHERE day=?", (td,))
        n_cards = self.db.scalar("SELECT COUNT(*) FROM cards")
        if due > 0 or reviewed > 0:
            target = min(20, due + reviewed)
            tasks.append({"id": "review", "icon": "cards", "title": f"Réviser {target} carte{'s' if target > 1 else ''}",
                          "detail": "Répétition espacée", "done": reviewed >= target and due == 0 or reviewed >= 20,
                          "progress": f"{min(reviewed, target)}/{target}", "link": "#/vocab/review"})
        t0 = _today_start_utc()
        new_today = self.db.scalar("SELECT COUNT(*) FROM cards WHERE created>=?", (t0,))
        if n_cards < 300:
            goal = min(5, int(s.get("new_words_per_day") or 10))
            cat = CURRICULUM.get(level, CURRICULUM["B1"])["vocab"][date.today().toordinal() % len(CURRICULUM.get(level, CURRICULUM["B1"])["vocab"])]
            tasks.append({"id": "new_words", "icon": "sparkle", "title": f"Apprendre {goal} nouveaux mots",
                          "detail": self.vocab_cats[cat]["label"], "done": new_today >= goal,
                          "progress": f"{min(new_today, goal)}/{goal}", "link": f"#/vocab/discover/{cat}"})
        # 2. Grammaire ciblée
        weak = self.weak_points(1)
        if weak:
            tid = weak[0]["id"]
            why = "Point faible détecté"
        else:
            tid = None
            for t in CURRICULUM.get(level, CURRICULUM["B1"])["grammar"]:
                m = self.topic_mastery(t)
                if not (m["mastery"] and m["mastery"] >= 0.8 and m["attempts"] >= 8):
                    tid = t
                    break
            tid = tid or CURRICULUM.get(level, CURRICULUM["B1"])["grammar"][date.today().toordinal() % 3]
            why = f"Programme {level}"
        done_g = self.db.scalar("SELECT COUNT(*) FROM attempts WHERE day=? AND topic=?", (td, tid))
        tasks.append({"id": "grammar", "icon": "book", "title": f"8 exercices : {self.topics[tid]['title']}",
                      "detail": why, "done": done_g >= 8, "progress": f"{min(done_g, 8)}/8",
                      "link": f"#/grammar/{tid}"})
        # 3. Compétence tournante : la moins travaillée sur 7 jours
        week = (date.today() - timedelta(days=7)).isoformat()
        usage = {
            "reading": self.db.scalar("SELECT COUNT(*) FROM attempts WHERE kind='reading' AND day>=?", (week,)),
            "listening": self.db.scalar("SELECT COUNT(*) FROM attempts WHERE kind IN ('listening','speaking') AND day>=?", (week,)),
            "chat": self.db.scalar("SELECT COUNT(*) FROM chat_messages WHERE role='user' AND ts>=?", (week,)),
        }
        if not self.config.api_key():
            usage.pop("chat")  # la conversation nécessite Gemini : ne pas la proposer sans clé
        focus = s.get("focus_skill")  # compétence la plus faible au test de niveau
        skill = min(usage, key=lambda k: (usage[k], 0 if k == focus else 1, k))
        if skill == "reading":
            n = self.db.scalar("SELECT COUNT(DISTINCT item_id) FROM attempts WHERE kind='reading' AND day=?", (td,))
            tasks.append({"id": "reading", "icon": "doc", "title": "Lire un texte et répondre aux questions",
                          "detail": f"Niveau {level}", "done": n >= 1, "progress": f"{min(n, 1)}/1", "link": "#/reading"})
        elif skill == "listening":
            n = self.db.scalar("SELECT COUNT(*) FROM attempts WHERE kind IN ('listening','speaking') AND day=?", (td,))
            tasks.append({"id": "listening", "icon": "headphones", "title": "5 exercices d'écoute ou de prononciation",
                          "detail": "Dictée, dialogue ou oral", "done": n >= 5, "progress": f"{min(n, 5)}/5",
                          "link": "#/listening"})
        else:
            n = self.db.scalar("SELECT COUNT(*) FROM chat_messages WHERE role='user' AND ts>=?", (t0,))
            tasks.append({"id": "chat", "icon": "chat", "title": "Converser : 6 messages en anglais",
                          "detail": "Avec votre professeur IA", "done": n >= 6, "progress": f"{min(n, 6)}/6",
                          "link": "#/chat"})
        # 4. Erreurs à revoir
        pending = self.db.scalar("SELECT COUNT(DISTINCT item_id) FROM attempts WHERE correct=0 AND reviewed=0 "
                                 "AND kind IN ('grammar','vocab')")
        fixed_today = self.db.scalar("SELECT COALESCE(SUM(correct),0) FROM sessions WHERE kind='mistakes' AND day=?", (td,))
        if pending >= 3 or fixed_today:
            tasks.append({"id": "mistakes", "icon": "redo", "title": "Corriger mes erreurs récentes",
                          "detail": f"{pending} erreur(s) en attente", "done": fixed_today >= 3 or pending == 0,
                          "progress": f"{min(fixed_today, 3)}/3", "link": "#/grammar/mistakes"})
        return {"tasks": tasks, "done": sum(1 for t in tasks if t["done"]), "total": len(tasks)}

    def dashboard(self):
        s = self.settings()
        return {
            "settings": s, "streak": self.streak(), "today": self.today_summary(s), "plan": self.daily_plan(),
            "level": self.level_estimate(), "due_cards": self.due_count(), "weak": self.weak_points(),
            "strong": self.strong_points(), "totals": self.totals(), "ai": self.ai_status(),
            "week": self.series(7),
        }

    def totals(self):
        att = self.db.one("SELECT COUNT(*) n, COALESCE(SUM(correct),0) c FROM attempts WHERE kind!='placement'")
        return {
            "exercises": att["n"], "correct": att["c"], "accuracy": (att["c"] / att["n"]) if att["n"] else None,
            "words_learned": self._cards_learned(), "words_mastered": self.db.scalar("SELECT COUNT(*) FROM cards WHERE interval>=21"),
            "cards": self.db.scalar("SELECT COUNT(*) FROM cards"),
            "reviews": self.db.scalar("SELECT COUNT(*) FROM reviews"),
            "seconds": self.db.scalar("SELECT COALESCE(SUM(seconds),0) FROM activity"),
            "xp": self.db.scalar("SELECT COALESCE(SUM(xp),0) FROM activity"),
            "chat_messages": self.db.scalar("SELECT COUNT(*) FROM chat_messages WHERE role='user'"),
            "chat_sessions": self.db.scalar("SELECT COUNT(*) FROM chat_sessions"),
            "texts_read": self.db.scalar("SELECT COUNT(DISTINCT item_id) FROM attempts WHERE kind='reading'"),
        }

    def series(self, days=30):
        start = date.today() - timedelta(days=days - 1)
        act = {r["day"]: r for r in self.db.q("SELECT * FROM activity WHERE day>=?", (start.isoformat(),))}
        att = {r["day"]: r for r in self.db.q("SELECT day, COUNT(*) n, SUM(correct) c FROM attempts WHERE day>=? "
                                              "GROUP BY day", (start.isoformat(),))}
        rev = {r["day"]: r for r in self.db.q("SELECT day, COUNT(*) n, SUM(grade>=2) c FROM reviews WHERE day>=? "
                                              "GROUP BY day", (start.isoformat(),))}
        out = []
        for i in range(days):
            d = (start + timedelta(days=i)).isoformat()
            a = act.get(d, {})
            t = att.get(d)
            r = rev.get(d)
            n = (t["n"] if t else 0) + (r["n"] if r else 0)
            c = (t["c"] if t else 0) + (r["c"] if r else 0)
            out.append({"day": d, "minutes": round((a.get("seconds") or 0) / 60, 1), "xp": a.get("xp") or 0,
                        "answers": n, "accuracy": (c / n) if n else None})
        return out

    def skill_breakdown(self):
        def acc(sql, args=()):
            r = self.db.one(sql, args)
            return {"value": (r["c"] / r["n"]) if r and r["n"] else None, "n": r["n"] if r else 0}
        out = {
            "grammar": acc("SELECT COUNT(*) n, SUM(correct) c FROM (SELECT correct FROM attempts WHERE kind='grammar' "
                           "ORDER BY id DESC LIMIT 100)"),
            "vocabulary": acc("SELECT COUNT(*) n, SUM(grade>=2) c FROM (SELECT grade FROM reviews ORDER BY id DESC LIMIT 200)"),
            "reading": acc("SELECT COUNT(*) n, SUM(correct) c FROM (SELECT correct FROM attempts WHERE kind='reading' "
                           "ORDER BY id DESC LIMIT 60)"),
            "listening": acc("SELECT COUNT(*) n, SUM(score) c FROM (SELECT score FROM attempts WHERE kind='listening' "
                             "ORDER BY id DESC LIMIT 60)"),
            "speaking": acc("SELECT COUNT(*) n, SUM(score) c FROM (SELECT score FROM attempts WHERE kind='speaking' "
                            "ORDER BY id DESC LIMIT 60)"),
        }
        msgs = self.db.q("SELECT meta FROM chat_messages WHERE role='user' AND meta IS NOT NULL ORDER BY id DESC LIMIT 50")
        ok = sum(1 for m in msgs if not (json.loads(m["meta"]).get("corrections")))
        out["conversation"] = {"value": (ok / len(msgs)) if msgs else None, "n": len(msgs)}
        return out

    def stats(self):
        topics = []
        for tid in self.topic_order:
            m = self.topic_mastery(tid)
            topics.append({"id": tid, "title": self.topics[tid]["title"], "mastery": m["mastery"], "attempts": m["attempts"]})
        history = self.db.q("SELECT * FROM sessions WHERE total>0 ORDER BY id DESC LIMIT 25")
        levels = self.db.q("SELECT day, level, reason FROM level_history ORDER BY id")
        errors_by_cat = {}
        for r in self.db.q("SELECT meta FROM chat_messages WHERE role='user' AND meta IS NOT NULL"):
            for c in json.loads(r["meta"]).get("corrections") or []:
                k = c.get("category") or "other"
                errors_by_cat[k] = errors_by_cat.get(k, 0) + 1
        return {"totals": self.totals(), "series": self.series(30), "skills": self.skill_breakdown(), "topics": topics,
                "history": history, "streak": self.streak(), "level": self.level_estimate(), "level_history": levels,
                "weak": self.weak_points(6), "strong": self.strong_points(6), "chat_errors": errors_by_cat,
                "today": self.today_summary()}

    # ================================================================ test de niveau
    def placement_step(self, start_level, answers):
        answered = {}
        order = []
        for a in answers or []:
            it = self.placement.get(a.get("id"))
            if not it:
                continue
            answered[it["id"]] = evaluate.basic_norm(a.get("answer", "")) == evaluate.basic_norm(it["answer"])
            if it["level"] not in order:
                order.append(it["level"])
        blocks = {lv: [i for i in self.placement.values() if i["level"] == lv] for lv in LEVELS}
        tested = [lv for lv in order if all(i["id"] in answered for i in blocks[lv])]
        scores = {lv: sum(1 for i in blocks[lv] if answered.get(i["id"])) for lv in tested}
        passed = [lv for lv in tested if scores[lv] >= 4]
        nxt = None
        if not tested:
            nxt = start_level if start_level in LEVELS else "A2"
        else:
            last = tested[-1]
            i = LEVELS.index(last)
            if last in passed:
                cand = LEVELS[i + 1] if i < 5 else None
            else:
                cand = LEVELS[i - 1] if i > 0 else None
            if cand and cand not in tested:
                nxt = cand
        if nxt:
            items = []
            for it in blocks[nxt]:
                opts = list(it["options"])
                random.shuffle(opts)
                items.append({"id": it["id"], "level": it["level"], "skill": it["skill"], "question": it["question"],
                              "options": opts, "passage": it.get("passage"), "audio": it.get("audio")})
            return {"done": False, "level": nxt, "items": items, "tested": tested}
        return {"done": True, "result": self._placement_result(answered, tested, scores, passed)}

    def _placement_result(self, answered, tested, scores, passed):
        level = max(passed, key=LEVELS.index) if passed else "A1"
        skills = {}
        for iid, ok in answered.items():
            sk = self.placement[iid]["skill"]
            skills.setdefault(sk, [0, 0])
            skills[sk][0] += 1 if ok else 0
            skills[sk][1] += 1
        detail = {"scores": scores, "skills": {k: {"correct": v[0], "total": v[1]} for k, v in skills.items()},
                  "tested": tested}
        self.db.ex("INSERT INTO placements(ts, level, details) VALUES(?,?,?)", (utc_now(), level, json.dumps(detail)))
        self.db.ex("INSERT INTO level_history(ts, day, level, reason) VALUES(?,?,?,?)",
                   (utc_now(), today(), level, "test de niveau"))
        self.db.set_setting("level", level)
        self.db.set_setting("onboarded", True)
        self._xp(30)
        weakest = sorted(((v[0] / v[1], k) for k, v in skills.items() if v[1]), key=lambda x: x[0])
        if weakest:
            self.db.set_setting("focus_skill", weakest[0][1])
        return {"level": level, "scores": scores, "skills": detail["skills"],
                "weakest_skill": weakest[0][1] if weakest else None,
                "path": self.path_progress(level)}

    # ================================================================ vocabulaire
    def due_count(self):
        return self.db.scalar("SELECT COUNT(*) FROM cards WHERE suspended=0 AND due<=?", (utc_now(),))

    def vocab_categories(self):
        out = []
        counts = {r["category"]: r["n"] for r in self.db.q("SELECT category, COUNT(*) n FROM cards GROUP BY category")}
        learned = {r["category"]: r["n"] for r in self.db.q("SELECT category, COUNT(*) n FROM cards WHERE interval>=4 "
                                                            "GROUP BY category")}
        for cid, c in self.vocab_cats.items():
            out.append({"id": cid, "label": c["label"], "icon": c["icon"], "bank": len(c["words"]),
                        "in_deck": counts.get(cid, 0), "learned": learned.get(cid, 0)})
        out.append({"id": "irregular_verbs", "label": "Verbes irréguliers", "icon": "verb", "bank": len(self.irregular),
                    "in_deck": counts.get("irregular_verbs", 0), "learned": learned.get("irregular_verbs", 0)})
        out.append({"id": "custom", "label": "Ma liste personnelle", "icon": "star", "bank": 0,
                    "in_deck": counts.get("custom", 0), "learned": learned.get("custom", 0)})
        return {"categories": out, "due": self.due_count(), "total_cards": sum(counts.values())}

    def vocab_words(self, category):
        in_deck = {r["w"] for r in self.db.q("SELECT lower(word) w FROM cards")}
        if category == "custom":
            rows = self.db.q("SELECT * FROM cards WHERE category='custom' ORDER BY id DESC")
            return {"category": "custom", "label": "Ma liste personnelle", "words": [self._card_public(r) for r in rows]}
        words = [dict(w, in_deck=w["word"].lower() in in_deck) for w in self.bank.values() if w["category"] == category]
        if not words:
            raise ApiError(404, "Catégorie inconnue")
        label = "Verbes irréguliers" if category == "irregular_verbs" else self.vocab_cats[category]["label"]
        return {"category": category, "label": label, "words": words}

    def vocab_discover(self, category, count=5):
        level = self.settings().get("level") or "B1"
        li = _lvl_idx(level)
        data = self.vocab_words(category)
        cands = [w for w in data["words"] if not w.get("in_deck")]
        cands.sort(key=lambda w: (abs(_lvl_idx(w.get("level")) - li) if _lvl_idx(w.get("level")) <= li + 1 else 9,
                                  random.random()))
        return {"category": category, "label": data["label"], "words": cands[:count], "remaining": len(cands)}

    @staticmethod
    def _card_public(r):
        out = dict(r)
        for k in ("synonyms", "collocations"):
            try:
                out[k] = json.loads(r.get(k) or "[]")
            except ValueError:
                out[k] = []
        return out

    def add_card(self, data):
        if data.get("bank_id"):
            w = self.bank.get(data["bank_id"])
            if not w:
                raise ApiError(404, "Mot introuvable")
            fields = dict(w, source="bank")
        else:
            word = (data.get("word") or "").strip()
            if not word or len(word) > 120:
                raise ApiError(400, "Indiquez un mot ou une expression.")
            fields = {
                "word": word, "translation": (data.get("translation") or "").strip()[:300],
                "ipa": (data.get("ipa") or "").strip()[:80], "pos": (data.get("pos") or "").strip()[:40],
                "example": (data.get("example") or "").strip()[:400],
                "example_fr": (data.get("example_fr") or "").strip()[:400],
                "synonyms": data.get("synonyms") or [], "collocations": data.get("collocations") or [],
                "category": data.get("category") or "custom", "level": data.get("level") if data.get("level") in LEVELS else "",
                "source": data.get("source") or "custom", "bank_id": None,
            }
            if not fields["translation"]:
                raise ApiError(400, "Indiquez une traduction (ou utilisez « Compléter avec l'IA »).")
        existing = self.db.one("SELECT id FROM cards WHERE lower(word)=lower(?)", (fields["word"],))
        if existing:
            return {"ok": True, "id": existing["id"], "existing": True}
        cid = self.db.ex(
            "INSERT INTO cards(word, translation, ipa, pos, example, example_fr, synonyms, collocations, category, level, "
            "source, bank_id, due, created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fields["word"], fields.get("translation", ""), fields.get("ipa", ""), fields.get("pos", ""),
             fields.get("example", ""), fields.get("example_fr", ""), json.dumps(fields.get("synonyms") or [], ensure_ascii=False),
             json.dumps(fields.get("collocations") or [], ensure_ascii=False), fields.get("category"), fields.get("level", ""),
             fields.get("source"), fields.get("bank_id"), utc_now(), utc_now()))
        return {"ok": True, "id": cid, "existing": False}

    def update_card(self, cid, data):
        c = self.db.one("SELECT * FROM cards WHERE id=?", (cid,))
        if not c:
            raise ApiError(404, "Carte introuvable")
        for k in ("translation", "example", "ipa"):
            if k in data:
                self.db.ex(f"UPDATE cards SET {k}=? WHERE id=?", (str(data[k])[:400], cid))
        if "suspended" in data:
            self.db.ex("UPDATE cards SET suspended=? WHERE id=?", (1 if data["suspended"] else 0, cid))
        return {"ok": True}

    def delete_card(self, cid):
        self.db.ex("DELETE FROM reviews WHERE card_id=?", (cid,))
        self.db.ex("DELETE FROM cards WHERE id=?", (cid,))
        return {"ok": True}

    def deck(self):
        rows = self.db.q("SELECT * FROM cards ORDER BY due")
        return {"cards": [self._card_public(r) for r in rows]}

    def due_cards(self, limit=30):
        rows = self.db.q("SELECT * FROM cards WHERE suspended=0 AND due<=? ORDER BY due LIMIT ?", (utc_now(), limit))
        out = []
        for r in rows:
            c = self._card_public(r)
            c["intervals"] = srs.preview_intervals(r)
            out.append(c)
        return {"cards": out, "due": self.due_count()}

    def review_card(self, cid, grade, session_id=None):
        c = self.db.one("SELECT * FROM cards WHERE id=?", (cid,))
        if not c:
            raise ApiError(404, "Carte introuvable")
        try:
            grade = int(grade)
        except (TypeError, ValueError):
            raise ApiError(400, "Note invalide")
        if grade not in (0, 1, 2, 3):
            raise ApiError(400, "Note invalide")
        r = srs.schedule(c, grade)
        self.db.ex("UPDATE cards SET ef=?, interval=?, reps=?, lapses=?, due=?, last_review=? WHERE id=?",
                   (r["ef"], r["interval"], r["reps"], r["lapses"], r["due"], utc_now(), cid))
        self.db.ex("INSERT INTO reviews(card_id, grade, ts, day) VALUES(?,?,?,?)", (cid, grade, utc_now(), today()))
        xp = XP["review"] + (XP["review_good"] if grade >= 2 else 0)
        self._xp(xp)
        self._bump_session(session_id, grade >= 2, xp)
        return {"ok": True, "next": r, "due": self.due_count()}

    def ai_words(self, category, count=8, theme=""):
        self._require_ai()
        level = self.settings().get("level") or "B1"
        if category in self.vocab_cats:
            label = self.vocab_cats[category]["label_en"]
        elif category == "irregular_verbs":
            label = "common irregular verbs (give the base form as 'word')"
        else:
            label = (theme or "").strip()[:80] or "useful everyday English"
        known = [r["word"] for r in self.db.q("SELECT word FROM cards")]
        known += [w["word"] for w in self.bank.values() if w["category"] == category]
        data = self.ai.generate_json("You are a lexicographer creating learner's dictionary entries for French speakers.",
                                     prompts.words_prompt(label, level, max(3, min(int(count), 15)), known),
                                     prompts.WORDS_SCHEMA, temperature=0.8)
        known_low = {k.lower() for k in known}
        words = []
        for w in data.get("words") or []:
            if not isinstance(w, dict) or not w.get("word") or str(w["word"]).lower() in known_low:
                continue
            w["category"] = category if category in self.vocab_cats else "custom"
            w["in_deck"] = False
            words.append(w)
        return {"words": words}

    def enrich_word(self, word, translation=""):
        self._require_ai()
        word = (word or "").strip()[:80]
        if not word:
            raise ApiError(400, "Mot manquant")
        data = self.ai.generate_json("You are a lexicographer for French-speaking learners of English.",
                                     prompts.enrich_prompt(word, translation), prompts.WORD_SCHEMA, temperature=0.2,
                                     max_tokens=1024)
        return {"word": data}

    # ================================================================ lecture
    def _reading_public(self, tid, t, source):
        qs = []
        for i, q in enumerate(t.get("questions") or []):
            opts = list(q.get("options") or [])
            if q.get("type") == "mcq":
                random.shuffle(opts)
            qs.append({"index": i, "type": q.get("type"), "skill": q.get("skill"), "question": q.get("question"),
                       "options": opts})
        return {"id": tid, "title": t.get("title"), "level": t.get("level"), "type": t.get("type"), "source": source,
                "text": t.get("text"), "glossary": t.get("glossary") or [], "questions": qs}

    def _get_text(self, tid):
        if tid in self.texts:
            return self.texts[tid], "builtin"
        row = self.db.get_item(tid)
        if row and row["kind"] == "reading":
            return row["payload"], "ai"
        raise ApiError(404, "Texte introuvable")

    def reading_list(self):
        scores = {r["item_id"]: r for r in self.db.q("SELECT item_id, AVG(correct) acc, MAX(ts) ts FROM attempts "
                                                     "WHERE kind='reading' GROUP BY item_id")}
        out = []
        for tid, t in self.texts.items():
            out.append({"id": tid, "title": t["title"], "level": t["level"], "type": t["type"], "source": "builtin",
                        "score": scores.get(tid, {}).get("acc"), "words": len(t["text"].split())})
        for r in self.db.q("SELECT id, payload, level, created FROM items WHERE kind='reading' ORDER BY created DESC"):
            p = json.loads(r["payload"])
            out.append({"id": r["id"], "title": p.get("title"), "level": r["level"], "type": p.get("type"), "source": "ai",
                        "score": scores.get(r["id"], {}).get("acc"), "words": len((p.get("text") or "").split())})
        return {"texts": out, "types": {k: v for k, v in prompts.TEXT_TYPES.items()}}

    def reading_get(self, tid):
        t, src = self._get_text(tid)
        return self._reading_public(tid, t, src)

    def reading_generate(self, level, text_type, topic):
        self._require_ai()
        level = level if level in LEVELS else (self.settings().get("level") or "B1")
        text_type = text_type if text_type in prompts.TEXT_TYPES else "article"
        topic = (topic or "").strip()[:150]
        titles = [json.loads(r["payload"]).get("title", "") for r in
                  self.db.q("SELECT payload FROM items WHERE kind='reading' ORDER BY created DESC LIMIT 20")]
        data = self.ai.generate_json("You are an expert writer of graded readers and ESL comprehension tests.",
                                     prompts.reading_prompt(level, text_type, topic, titles), prompts.READING_SCHEMA,
                                     temperature=0.9)
        if not data.get("text") or not data.get("questions"):
            raise GeminiError("bad_response", "empty text")
        data["level"] = level
        data["type"] = text_type
        data["questions"] = [self._clean_question(q) for q in data["questions"] if self._clean_question(q)]
        tid = "ai:" + uuid.uuid4().hex[:12]
        self.db.save_item(tid, "reading", "reading", text_type, level, "ai", data)
        return self._reading_public(tid, data, "ai")

    @staticmethod
    def _clean_question(q):
        if not isinstance(q, dict) or not q.get("question") or not str(q.get("answer", "")).strip():
            return None
        t = q.get("type")
        opts = [str(o) for o in (q.get("options") or []) if str(o).strip()]
        if t == "true_false":
            opts = ["True", "False"]
            a = str(q["answer"]).strip().lower()
            q["answer"] = "True" if a.startswith("t") else "False"
        elif t == "mcq":
            if len(opts) < 2:
                t = "open"
                opts = []
            elif evaluate.basic_norm(q["answer"]) not in [evaluate.basic_norm(o) for o in opts]:
                opts.append(str(q["answer"]))
        else:
            t = "open"
            opts = []
        q["type"] = t
        q["options"] = opts
        q["skill"] = q.get("skill") if q.get("skill") in ("comprehension", "vocabulary") else "comprehension"
        return q

    def reading_submit(self, tid, answers, kind="reading"):
        if kind == "dialogue":
            t, src = self._get_dialogue(tid)
        else:
            t, src = self._get_text(tid)
        answers = answers or {}
        results = []
        open_items = []
        for i, q in enumerate(t.get("questions") or []):
            ua = str(answers.get(str(i), answers.get(i, "")) or "").strip()[:600]
            res = {"index": i, "answer": q["answer"], "user_answer": ua, "explanation_fr": q.get("explanation_fr", ""),
                   "type": q["type"], "feedback_fr": "", "method": "local"}
            if q["type"] in ("mcq", "true_false"):
                res["correct"] = evaluate.basic_norm(ua) == evaluate.basic_norm(q["answer"])
            elif not ua:
                res["correct"] = False
            elif evaluate.matches(ua, [q["answer"]]):
                res["correct"] = True
            else:
                res["correct"] = None
                open_items.append((i, q, ua))
            results.append(res)
        ai_error = None
        if open_items:
            if self.config.api_key():
                try:
                    text = t.get("text") or "\n".join(f"{ln['speaker']}: {ln['text']}" for ln in t.get("lines", []))
                    ev = self.ai.generate_json(
                        "You are a fair English teacher grading reading comprehension answers.",
                        prompts.reading_eval_prompt(text, [{"question": q["question"], "answer": q["answer"],
                                                            "user_answer": ua} for _, q, ua in open_items]),
                        prompts.BATCH_EVAL_SCHEMA, temperature=0.1, max_tokens=2048)
                    by_idx = {r.get("index"): r for r in ev.get("results") or []}
                    for k, (i, q, ua) in enumerate(open_items):
                        r = by_idx.get(k)
                        if r is not None:
                            results[i]["correct"] = bool(r.get("correct"))
                            results[i]["feedback_fr"] = str(r.get("feedback_fr") or "")
                            results[i]["method"] = "ai"
                except GeminiError as e:
                    ai_error = e.to_dict()
            for i, _, _ in open_items:
                if results[i]["correct"] is None:
                    results[i]["correct"] = False
                    results[i]["method"] = "uncertain"
        level = t.get("level") or "B1"
        akind = "listening" if kind == "dialogue" else "reading"
        session = self.start_session(akind, t.get("title"))["id"]
        total_xp = 0
        for res, q in zip(results, t.get("questions") or []):
            xp = XP["reading"] if res["correct"] else 1
            total_xp += xp
            res["attempt_id"] = self.db.ex(
                "INSERT INTO attempts(item_id, kind, topic, level, format, correct, score, user_answer, expected, prompt, "
                "feedback, ts, day, session_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, akind, q.get("skill", "comprehension") if kind != "dialogue" else "dialogue", level, q["type"],
                 1 if res["correct"] else 0, 1.0 if res["correct"] else 0.0, res["user_answer"], q["answer"],
                 q["question"], res["feedback_fr"], utc_now(), today(), session))
            self._bump_session(session, res["correct"], xp)
        self._xp(total_xp)
        score = sum(1 for r in results if r["correct"]) / len(results) if results else 0
        return {"results": results, "score": score, "summary_fr": t.get("summary_fr", ""), "ai_error": ai_error,
                "text": t.get("text"), "lines": t.get("lines")}

    # ================================================================ écoute / oral
    def listening_home(self):
        level = self.settings().get("level") or "B1"
        dlg = [{"id": d["id"], "title": d["title"], "level": d["level"], "source": "builtin"} for d in self.dialogues.values()]
        for r in self.db.q("SELECT id, payload, level FROM items WHERE kind='dialogue' ORDER BY created DESC LIMIT 30"):
            dlg.append({"id": r["id"], "title": json.loads(r["payload"]).get("title"), "level": r["level"], "source": "ai"})
        done = {r["item_id"]: r["acc"] for r in self.db.q("SELECT item_id, AVG(correct) acc FROM attempts "
                                                          "WHERE kind='listening' AND topic='dialogue' GROUP BY item_id")}
        for d in dlg:
            d["score"] = done.get(d["id"])
        return {"level": level, "dictation_levels": list(self.dictations.keys()), "dialogues": dlg,
                "pronunciation_count": len(self.pron)}

    def dictation_set(self, level, count=6):
        level = level if level in self.dictations else "B1"
        sents = list(self.dictations[level])
        random.shuffle(sents)
        return {"level": level, "sentences": [{"en": s[0], "fr": s[1]} for s in sents[:count]]}

    def pronunciation_set(self, level=None):
        level = level or self.settings().get("level") or "B1"
        li = _lvl_idx(level)
        items = sorted(self.pron, key=lambda p: (abs(_lvl_idx(p["level"]) - li), random.random()))
        return {"sentences": items[:8]}

    def ai_sentences(self, level, purpose, count=6):
        self._require_ai()
        level = level if level in LEVELS else (self.settings().get("level") or "B1")
        purpose = "pronunciation" if purpose == "pronunciation" else "dictation"
        data = self.ai.generate_json("You are an English pronunciation and listening coach for French speakers.",
                                     prompts.sentences_prompt(level, max(3, min(int(count), 10)), purpose),
                                     prompts.SENTENCES_SCHEMA, temperature=0.9)
        out = [s for s in data.get("sentences") or [] if isinstance(s, dict) and s.get("en")]
        for s in out:
            s["level"] = level
        return {"sentences": out, "level": level}

    def record_speech(self, kind, expected, answer, level=None, alternatives=None):
        kind = "speaking" if kind == "speaking" else "listening"
        expected = (expected or "").strip()[:400]
        if not expected:
            raise ApiError(400, "Phrase attendue manquante")
        cands = [answer or ""] + list(alternatives or [])[:5]
        best = None
        for c in cands:
            score, marks = evaluate.word_diff(expected, c)
            if best is None or score > best[0]:
                best = (score, marks, c)
        score, marks, used = best
        level = level if level in LEVELS else (self.settings().get("level") or "B1")
        xp = round(XP["listening"] * score)
        self.db.ex("INSERT INTO attempts(item_id, kind, topic, level, format, correct, score, user_answer, expected, prompt, "
                   "ts, day) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   ("speech", kind, "pronunciation" if kind == "speaking" else "dictation", level, kind,
                    1 if score >= 0.8 else 0, score, used[:400], expected, expected, utc_now(), today()))
        self._xp(xp)
        return {"score": score, "marks": [{"word": w, "ok": ok} for w, ok in marks], "used": used, "xp": xp}

    def _get_dialogue(self, did):
        if did in self.dialogues:
            return self.dialogues[did], "builtin"
        row = self.db.get_item(did)
        if row and row["kind"] == "dialogue":
            return row["payload"], "ai"
        raise ApiError(404, "Dialogue introuvable")

    def dialogue_get(self, did):
        d, src = self._get_dialogue(did)
        pub = self._reading_public(did, d, src)
        pub.pop("text", None)
        pub["lines"] = d.get("lines")
        pub["speakers"] = d.get("speakers")
        pub["context_fr"] = d.get("context_fr", "")
        return pub

    def dialogue_generate(self, level, situation):
        self._require_ai()
        level = level if level in LEVELS else (self.settings().get("level") or "B1")
        data = self.ai.generate_json("You write natural, realistic dialogues for English listening practice.",
                                     prompts.dialogue_prompt(level, (situation or "").strip()[:150]),
                                     prompts.DIALOGUE_SCHEMA, temperature=0.9)
        if not data.get("lines"):
            raise GeminiError("bad_response", "no lines")
        data["level"] = level
        data["questions"] = [q for q in (self._clean_question(q) for q in data.get("questions") or []) if q]
        did = "ai:" + uuid.uuid4().hex[:12]
        self.db.save_item(did, "dialogue", "dialogue", "dialogue", level, "ai", data)
        return self.dialogue_get(did)

    # ================================================================ conversation
    def chat_sessions(self):
        rows = self.db.q("SELECT s.*, (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id=s.id AND m.role='user') n "
                         "FROM chat_sessions s ORDER BY updated DESC")
        for r in rows:
            r.pop("summary", None)
            r["has_recap"] = bool(r.pop("recap", None))
        return {"sessions": rows, "topics": CHAT_TOPICS,
                "personas": {k: {"name": v["name"], "label": v["label"]} for k, v in prompts.PERSONAS.items()}}

    def _messages(self, sid):
        rows = self.db.q("SELECT * FROM chat_messages WHERE session_id=? ORDER BY id", (sid,))
        for r in rows:
            r["meta"] = json.loads(r["meta"]) if r["meta"] else None
        return rows

    def chat_get(self, sid):
        s = self.db.one("SELECT * FROM chat_sessions WHERE id=?", (sid,))
        if not s:
            raise ApiError(404, "Conversation introuvable")
        s["recap"] = json.loads(s["recap"]) if s.get("recap") else None
        s.pop("summary", None)
        return {"session": s, "messages": self._messages(sid)}

    def chat_create(self, mode, persona, topic, level=None):
        self._require_ai()
        mode = mode if mode in prompts.MODES else "natural"
        persona = persona if persona in prompts.PERSONAS else "kind"
        topic = (topic or CHAT_TOPICS[0]).strip()[:200]
        level = level if level in LEVELS else (self.settings().get("level") or "B1")
        system = prompts.chat_system(level, persona, mode, topic, [w["title"] for w in self.weak_points(3)])
        data = self.ai.generate_json(system, [{"role": "user", "text": prompts.CHAT_OPENER}], prompts.CHAT_SCHEMA,
                                     temperature=0.9, max_tokens=2048)
        reply = str(data.get("reply") or "").strip()
        if not reply:
            raise GeminiError("bad_response", "empty reply")
        title = topic if len(topic) < 60 else topic[:57] + "…"
        log = self.start_session("chat", title)["id"]
        sid = self.db.ex("INSERT INTO chat_sessions(title, mode, persona, topic, level, created, updated, log_session_id) "
                         "VALUES(?,?,?,?,?,?,?,?)", (title, mode, persona, topic, level, utc_now(), utc_now(), log))
        self.db.ex("INSERT INTO chat_messages(session_id, role, content, meta, ts) VALUES(?,?,?,?,?)",
                   (sid, "model", reply, None, utc_now()))
        self.db.set_setting("chat_mode", mode)
        self.db.set_setting("chat_persona", persona)
        return self.chat_get(sid)

    def chat_update(self, sid, data):
        s = self.db.one("SELECT * FROM chat_sessions WHERE id=?", (sid,))
        if not s:
            raise ApiError(404, "Conversation introuvable")
        if data.get("mode") in prompts.MODES:
            self.db.ex("UPDATE chat_sessions SET mode=? WHERE id=?", (data["mode"], sid))
        if data.get("persona") in prompts.PERSONAS:
            self.db.ex("UPDATE chat_sessions SET persona=? WHERE id=?", (data["persona"], sid))
        if data.get("level") in LEVELS:
            self.db.ex("UPDATE chat_sessions SET level=? WHERE id=?", (data["level"], sid))
        return self.chat_get(sid)

    def _chat_contents(self, s, msgs):
        """Historique envoyé à Gemini : début + résumé si la conversation est longue."""
        keep = 24
        if len(msgs) > 40:
            older = msgs[:-keep]
            if s.get("summarized_upto", 0) < len(older):
                try:
                    transcript = "\n".join(f"{'Learner' if m['role'] == 'user' else 'Tutor'}: {m['content']}" for m in older)
                    prev = s.get("summary") or ""
                    summ = self.ai.generate(
                        "Summarise conversations concisely.",
                        f"Previous summary:\n{prev}\n\nConversation:\n{transcript}\n\nWrite a compact summary (max 150 "
                        "words) of everything important: topics, facts and opinions the learner shared, names, plans, "
                        "recurring mistakes.", temperature=0.2, max_tokens=600)
                    self.db.ex("UPDATE chat_sessions SET summary=?, summarized_upto=? WHERE id=?",
                               (summ.strip(), len(older), s["id"]))
                    s["summary"] = summ.strip()
                except GeminiError:
                    pass
            recent = msgs[-keep:]
            contents = [{"role": "user", "text": "(The conversation started earlier; see the summary in your instructions.)"}]
        else:
            recent = msgs
            contents = [{"role": "user", "text": prompts.CHAT_OPENER}]
        for m in recent:
            contents.append({"role": "user" if m["role"] == "user" else "model", "text": m["content"]})
        return contents

    def chat_send(self, sid, text):
        s = self.db.one("SELECT * FROM chat_sessions WHERE id=?", (sid,))
        if not s:
            raise ApiError(404, "Conversation introuvable")
        text = (text or "").strip()
        if not text:
            raise ApiError(400, "Message vide")
        if len(text) > 2000:
            raise ApiError(400, "Message trop long (2000 caractères max).")
        self._require_ai()
        msgs = self._messages(sid)
        uid =self.db.ex("INSERT INTO chat_messages(session_id, role, content, meta, ts) VALUES(?,?,?,?,?)",
                         (sid, "user", text, None, utc_now()))
        msgs.append({"id": uid, "role": "user", "content": text, "meta": None})
        return self._chat_reply(s, msgs)

    def chat_retry(self, sid):
        s = self.db.one("SELECT * FROM chat_sessions WHERE id=?", (sid,))
        if not s:
            raise ApiError(404, "Conversation introuvable")
        msgs = self._messages(sid)
        if not msgs or msgs[-1]["role"] != "user":
            raise ApiError(400, "Rien à renvoyer")
        self._require_ai()
        return self._chat_reply(s, msgs)

    def _chat_reply(self, s, msgs):
        contents = self._chat_contents(s, msgs)  # peut mettre à jour s["summary"]
        system = prompts.chat_system(s["level"], s["persona"], s["mode"], s["topic"],
                                     [w["title"] for w in self.weak_points(3)], s.get("summary") or "")
        data = self.ai.generate_json(system, contents, prompts.CHAT_SCHEMA, temperature=0.85, max_tokens=3000)
        reply = str(data.get("reply") or "").strip()
        if not reply:
            raise GeminiError("bad_response", "empty reply")
        corrections = []
        for c in data.get("corrections") or []:
            if not isinstance(c, dict):
                continue
            o, cr = str(c.get("original") or "").strip(), str(c.get("corrected") or "").strip()
            if not o or not cr or evaluate.basic_norm(o) == evaluate.basic_norm(cr):
                continue
            corrections.append({"original": o, "corrected": cr, "category": c.get("category") or "other",
                                "explanation_fr": str(c.get("explanation_fr") or ""), "example": str(c.get("example") or "")})
        better = str(data.get("better_version") or "").strip()
        user_msg = msgs[-1]
        if better and evaluate.basic_norm(better) == evaluate.basic_norm(user_msg["content"]):
            better = ""
        meta = {"corrections": corrections, "better_version": better,
                "level_estimate": data.get("level_estimate") if data.get("level_estimate") in LEVELS else None}
        self.db.ex("UPDATE chat_messages SET meta=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), user_msg["id"]))
        mid = self.db.ex("INSERT INTO chat_messages(session_id, role, content, meta, ts) VALUES(?,?,?,?,?)",
                         (s["id"], "model", reply, None, utc_now()))
        self.db.ex("UPDATE chat_sessions SET updated=? WHERE id=?", (utc_now(), s["id"]))
        self._xp(XP["chat"])
        self._bump_session(s.get("log_session_id"), not corrections, XP["chat"])
        return {"user_message": {"id": user_msg["id"], "role": "user", "content": user_msg["content"], "meta": meta},
                "reply": {"id": mid, "role": "model", "content": reply, "meta": None}, "mode": s["mode"]}

    def chat_recap(self, sid):
        self._require_ai()
        s = self.db.one("SELECT * FROM chat_sessions WHERE id=?", (sid,))
        if not s:
            raise ApiError(404, "Conversation introuvable")
        msgs = self._messages(sid)
        if sum(1 for m in msgs if m["role"] == "user") == 0:
            raise ApiError(400, "Écrivez au moins un message avant de demander un bilan.")
        transcript = "\n".join(f"{'Learner' if m['role'] == 'user' else 'Tutor'}: {m['content']}" for m in msgs[-80:])
        corr = [c for m in msgs if m["role"] == "user" and m["meta"] for c in m["meta"].get("corrections") or []]
        data = self.ai.generate_json("You are an expert English teacher writing feedback for a French-speaking learner.",
                                     prompts.recap_prompt(s["level"], transcript, json.dumps(corr, ensure_ascii=False)[:12000]),
                                     prompts.RECAP_SCHEMA, temperature=0.3, max_tokens=4096)
        data["corrections"] = corr
        n_user = sum(1 for m in msgs if m["role"] == "user")
        data["stats"] = {"messages": n_user, "with_errors": sum(1 for m in msgs if m["role"] == "user" and m["meta"]
                                                                and m["meta"].get("corrections")),
                         "errors": len(corr)}
        self.db.ex("UPDATE chat_sessions SET recap=? WHERE id=?", (json.dumps(data, ensure_ascii=False), sid))
        return {"recap": data}

    def chat_hint(self, sid):
        self._require_ai()
        s = self.db.one("SELECT * FROM chat_sessions WHERE id=?", (sid,))
        if not s:
            raise ApiError(404, "Conversation introuvable")
        last = self.db.one("SELECT content FROM chat_messages WHERE session_id=? AND role='model' ORDER BY id DESC LIMIT 1",
                           (sid,))
        data = self.ai.generate_json("You help a learner of English reply in a conversation.",
                                     prompts.hint_prompt(s["level"], last["content"] if last else ""),
                                     prompts.HINT_SCHEMA, temperature=0.9, max_tokens=1024)
        return {"suggestions": data.get("suggestions") or []}

    def chat_delete(self, sid):
        self.db.ex("DELETE FROM chat_messages WHERE session_id=?", (sid,))
        self.db.ex("DELETE FROM chat_sessions WHERE id=?", (sid,))
        return {"ok": True}

    def translate(self, text):
        self._require_ai()
        text = (text or "").strip()[:2000]
        if not text:
            raise ApiError(400, "Texte vide")
        return self.ai.generate_json("You are a professional English-French translator.", prompts.translate_prompt(text),
                                     prompts.TRANSLATE_SCHEMA, temperature=0.2, max_tokens=1500)

    # ================================================================ données
    def export(self):
        return {"app": "EnglishLearning", "version": VERSION, "exported": utc_now(), "data": self.db.export_all()}

    def import_data(self, payload):
        if not isinstance(payload, dict) or payload.get("app") != "EnglishLearning" or "data" not in payload:
            raise ApiError(400, "Ce fichier n'est pas une sauvegarde English Coach valide.")
        try:
            daily_backup(self.db, os.path.join(self.data_dir, "backups"))
            self.db.backup_to(os.path.join(self.data_dir, "backups", f"avant-import-{int(time.time())}.db"))
        except Exception:
            pass
        try:
            self.db.import_all(payload["data"])
        except Exception as e:
            raise ApiError(400, f"Import impossible : {e}")
        return {"ok": True}

    def reset(self):
        try:
            self.db.backup_to(os.path.join(self.data_dir, "backups", f"avant-reinitialisation-{int(time.time())}.db"))
        except Exception:
            pass
        self.db.reset_all()
        try:
            self.lessons.reset_files(os.path.join(self.data_dir, "backups"))
        except OSError:
            pass
        return {"ok": True}
