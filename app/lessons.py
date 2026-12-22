"""« Mes cours » : leçons importées en photo, analysées une seule fois par Gemini, parcours adaptatif,
correction détaillée et évaluation finale aux critères explicites.

Confidentialité : les images restent dans le dossier de données local (jamais dans le projet). Elles ne
partent vers Gemini que lors de l'analyse initiale, de l'analyse de pages ajoutées ou d'une réanalyse
demandée explicitement pour une page ; tout le reste du parcours utilise le cours validé, en texte.
"""
import base64
import binascii
import json
import os
import random
import re
import shutil
import struct
import uuid

from . import evaluate
from . import lesson_prompts as LP
from .db import today, utc_now
from .gemini import GeminiError
from .prompts import LEVELS

MAX_PAGES = 10
MAX_IMAGE_BYTES = 4 * 1024 * 1024           # après compression dans la fenêtre (~0,3 à 1,5 Mo en pratique)
MIN_IMAGE_SIDE = 300                         # en dessous, le texte n'est pas lisible
MAX_REQUEST_IMAGE_BYTES = 12 * 1024 * 1024   # par requête Gemini (limite des données en ligne : 20 Mo)
MAX_STEPS = 14
MAX_REMEDIATION_PER_NOTION = 2
FINAL_THRESHOLDS = {"weighted": 0.75, "notion": 0.60, "production": 0.65, "hard": 0.60, "answered": 8}
DIFF_WEIGHT = {1: 1.0, 2: 1.5, 3: 2.0}
ERROR_LABELS = {
    "none": "Réponse correcte", "unnatural": "Correct, mais formulation peu naturelle",
    "spelling": "Correct, avec une faute d'orthographe", "grammar": "Erreur de grammaire",
    "meaning": "Erreur de sens", "incomplete": "Réponse incomplète", "off_task": "Consigne non respectée",
    "wrong_choice": "Mauvais choix", "empty": "Sans réponse",
}
ERROR_SCORES = {"none": 1.0, "unnatural": 0.85, "spelling": 0.75}
JSON_FIELDS = ("analysis", "goal", "plan", "result", "log")
OBJECTIVE_PRESETS = {
    "understand": "Je veux simplement comprendre et connaître les règles.",
    "use": "Je veux être capable d'utiliser correctement ces règles dans des phrases.",
    "level": "Je veux maîtriser cette leçon au niveau choisi.",
    "hard": "Je veux être capable de faire des exercices difficiles sans aucune aide.",
    "exam": "Je veux préparer une évaluation (contrôle, examen).",
    "exceptions": "Je veux maîtriser parfaitement les exceptions.",
}


class BinaryResponse:
    """Réponse non JSON (image d'une page)."""

    def __init__(self, data, ctype):
        self.data = data
        self.ctype = ctype


def _api_error(status, message):
    from .core import ApiError  # import tardif (core importe ce module)
    return ApiError(status, message)


def _loads(v, default=None):
    if v is None:
        return default
    try:
        return json.loads(v)
    except ValueError:
        return default


def _s(v, n=2000):
    return str(v if v is not None else "").strip()[:n]


_ORIENT_PROBLEM = re.compile(r"pivot|tourn|rotat|envers|inclin|pench|couch|vertical|horizontal|\b(90|180|270)\b", re.I)


def _orientation_note(v):
    """Ne garde la remarque d'orientation que si elle signale un problème (pas « page orientée normalement »)."""
    note = _s(v, 200)
    return note if _ORIENT_PROBLEM.search(note) else ""


def _str_list(v, n=20, size=400):
    return [_s(x, size) for x in (v or []) if isinstance(x, (str, int, float)) and _s(x, size)][:n]


# ---------------------------------------------------------------- images
def sniff_image(data):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None, None


def image_size(data, mime):
    """Dimensions lues dans l'en-tête (sans bibliothèque). (0, 0) si inconnues."""
    try:
        if mime == "image/png":
            return struct.unpack(">II", data[16:24])
        if mime == "image/webp":
            chunk = data[12:16]
            if chunk == b"VP8X":
                w = int.from_bytes(data[24:27], "little") + 1
                h = int.from_bytes(data[27:30], "little") + 1
                return w, h
            if chunk == b"VP8 ":
                w, h = struct.unpack("<HH", data[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if chunk == b"VP8L":
                b = int.from_bytes(data[21:25], "little")
                return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
        if mime == "image/jpeg":
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    except (struct.error, IndexError):
        pass
    return 0, 0


def decode_image(body):
    """Valide une image envoyée par la fenêtre : base64, type réel, poids, dimensions."""
    raw = body.get("data") or ""
    if isinstance(raw, str) and raw.startswith("data:"):
        raw = raw.split(",", 1)[-1]
    if not isinstance(raw, str) or not raw:
        raise _api_error(400, "Image manquante.")
    if len(raw) > MAX_IMAGE_BYTES * 4 // 3 + 16:
        raise _api_error(413, "Image trop volumineuse, même après compression (4 Mo maximum).")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise _api_error(400, "Image illisible (données invalides).")
    if len(data) > MAX_IMAGE_BYTES:
        raise _api_error(413, "Image trop volumineuse, même après compression (4 Mo maximum).")
    mime, ext = sniff_image(data)
    if not mime:
        raise _api_error(415, "Format non accepté : utilisez une image JPG, PNG ou WEBP.")
    w, h = image_size(data, mime)
    if w and h and min(w, h) < MIN_IMAGE_SIDE:
        raise _api_error(400, f"Image trop petite ({w}×{h} px) : le texte ne serait pas lisible.")
    return data, mime, ext, w, h


# ---------------------------------------------------------------- service
class LessonService:
    def __init__(self, coach):
        self.c = coach
        self.db = coach.db
        self.root = os.path.join(coach.data_dir, "lessons")

    # ------------------------------------------------------------ outils
    def _dir(self, lid):
        d = os.path.join(self.root, str(int(lid)))
        os.makedirs(d, exist_ok=True)
        return d

    def _row(self, lid):
        r = self.db.one("SELECT * FROM lessons WHERE id=?", (lid,))
        if not r:
            raise _api_error(404, "Leçon introuvable.")
        for k in JSON_FIELDS:
            r[k] = _loads(r[k], [] if k == "log" else None)
        return r

    def _save(self, lid, **fields):
        sets, vals = [], []
        for k, v in fields.items():
            if k in JSON_FIELDS:
                v = json.dumps(v, ensure_ascii=False) if v is not None else None
            sets.append(f"{k}=?")
            vals.append(v)
        sets.append("updated=?")
        vals.append(utc_now())
        self.db.ex(f"UPDATE lessons SET {', '.join(sets)} WHERE id=?", (*vals, lid))

    def _pages(self, lid, with_file=False):
        cols = "id, ord, mime, bytes, width, height, name, analyzed, created" + (", file" if with_file else "")
        return self.db.q(f"SELECT {cols} FROM lesson_pages WHERE lesson_id=? ORDER BY ord, id", (lid,))

    def _page(self, lid, pid):
        p = self.db.one("SELECT * FROM lesson_pages WHERE id=? AND lesson_id=?", (pid, lid))
        if not p:
            raise _api_error(404, "Page introuvable.")
        return p

    def _renumber(self, lid):
        for i, p in enumerate(self._pages(lid)):
            self.db.ex("UPDATE lesson_pages SET ord=? WHERE id=?", (i + 1, p["id"]))

    @staticmethod
    def _notion_map(analysis):
        return {n["id"]: n for n in (analysis or {}).get("notions") or []}

    # ------------------------------------------------------------ vues publiques
    def _public_step(self, s, idx):
        return {k: s.get(k) for k in ("id", "title_fr", "aim_fr", "kind", "notions", "formats", "difficulty", "count",
                                      "status", "score", "remedial", "final", "intro_fr", "per_notion", "round")} | {
            "index": idx, "n_items": len(s.get("items") or [])}

    def get(self, lid):
        L = self._row(lid)
        plan = L["plan"]
        out = {k: L[k] for k in ("id", "title", "status", "created", "updated", "analysis", "goal", "current_step",
                                 "result", "log")}
        out["pages"] = self._pages(lid)
        out["plan"] = None
        if plan:
            out["plan"] = {k: plan.get(k) for k in ("objective_fr", "warnings_fr", "round", "created")}
            out["plan"]["steps"] = [self._public_step(s, i) for i, s in enumerate(plan["steps"])]
        out["notion_stats"] = self.notion_stats(lid, L)
        out["limits"] = {"max_pages": MAX_PAGES, "max_bytes": MAX_IMAGE_BYTES}
        out["presets"] = OBJECTIVE_PRESETS
        out["pending_pages"] = sum(1 for p in out["pages"] if not p["analyzed"])
        return out

    def list(self):
        out = []
        for r in self.db.q("SELECT id, title, status, created, updated, plan, result, goal FROM lessons "
                           "ORDER BY updated DESC"):
            plan = _loads(r["plan"], None)
            steps = (plan or {}).get("steps") or []
            res = _loads(r["result"], None)
            goal = _loads(r["goal"], None) or {}
            first = self.db.one("SELECT id FROM lesson_pages WHERE lesson_id=? ORDER BY ord LIMIT 1", (r["id"],))
            out.append({
                "id": r["id"], "title": r["title"], "status": r["status"], "created": r["created"],
                "updated": r["updated"], "pages": self.db.scalar("SELECT COUNT(*) FROM lesson_pages WHERE lesson_id=?",
                                                                 (r["id"],)),
                "first_page": first["id"] if first else None,
                "steps_total": len(steps), "steps_done": sum(1 for s in steps if s.get("status") == "done"),
                "level": goal.get("level"),
                "final": {"achieved": res.get("achieved"), "weighted": res.get("weighted"),
                          "target": res.get("target")} if res else None,
            })
        return {"lessons": out, "limits": {"max_pages": MAX_PAGES, "max_bytes": MAX_IMAGE_BYTES}}

    # ------------------------------------------------------------ leçons et pages
    def create(self, title=""):
        now = utc_now()
        lid = self.db.ex("INSERT INTO lessons(title, status, created, updated, current_step, log) VALUES(?,?,?,?,0,?)",
                         (_s(title, 120) or "Nouveau cours", "draft", now, now, "[]"))
        return self.get(lid)

    def rename(self, lid, title):
        title = _s(title, 120)
        if not title:
            raise _api_error(400, "Titre vide.")
        self._row(lid)
        self._save(lid, title=title)
        return self.get(lid)

    def add_page(self, lid, body):
        self._row(lid)
        if self.db.scalar("SELECT COUNT(*) FROM lesson_pages WHERE lesson_id=?", (lid,)) >= MAX_PAGES:
            raise _api_error(400, f"{MAX_PAGES} pages au maximum par leçon.")
        data, mime, ext, w, h = decode_image(body)
        fname = f"page-{uuid.uuid4().hex[:10]}.{ext}"
        with open(os.path.join(self._dir(lid), fname), "wb") as f:
            f.write(data)
        ord_ = self.db.scalar("SELECT COALESCE(MAX(ord),0) FROM lesson_pages WHERE lesson_id=?", (lid,)) + 1
        self.db.ex("INSERT INTO lesson_pages(lesson_id, ord, file, mime, bytes, width, height, name, created, analyzed) "
                   "VALUES(?,?,?,?,?,?,?,?,?,0)", (lid, ord_, fname, mime, len(data), w, h, _s(body.get("name"), 120),
                                                   utc_now()))
        self._save(lid)
        return self.get(lid)

    def replace_page(self, lid, pid, body):
        p = self._page(lid, pid)
        data, mime, ext, w, h = decode_image(body)
        fname = f"page-{uuid.uuid4().hex[:10]}.{ext}"
        with open(os.path.join(self._dir(lid), fname), "wb") as f:
            f.write(data)
        self._remove_file(lid, p["file"])
        self.db.ex("UPDATE lesson_pages SET file=?, mime=?, bytes=?, width=?, height=?, name=?, analyzed=0 WHERE id=?",
                   (fname, mime, len(data), w, h, _s(body.get("name"), 120) or p["name"], pid))
        self._save(lid)
        return self.get(lid)

    def _remove_file(self, lid, fname):
        if fname and "/" not in fname and "\\" not in fname and ".." not in fname:
            try:
                os.remove(os.path.join(self.root, str(int(lid)), fname))
            except OSError:
                pass

    def delete_page(self, lid, pid):
        p = self._page(lid, pid)
        self._remove_file(lid, p["file"])
        self.db.ex("DELETE FROM lesson_pages WHERE id=?", (pid,))
        self._renumber(lid)
        self._save(lid)
        return self.get(lid)

    def reorder(self, lid, ids):
        pages = self._pages(lid)
        ids = [int(i) for i in ids or []]
        if sorted(ids) != sorted(p["id"] for p in pages):
            raise _api_error(400, "Ordre des pages invalide.")
        for i, pid in enumerate(ids):
            self.db.ex("UPDATE lesson_pages SET ord=? WHERE id=? AND lesson_id=?", (i + 1, pid, lid))
        self._save(lid)
        return self.get(lid)

    def page_image(self, lid, pid):
        p = self._page(lid, pid)
        path = os.path.join(self.root, str(int(lid)), p["file"])
        try:
            with open(path, "rb") as f:
                return BinaryResponse(f.read(), p["mime"])
        except OSError:
            raise _api_error(404, "Image absente de cet ordinateur.")

    def delete(self, lid):
        self._row(lid)
        pattern = f"lesson:{int(lid)}:%"
        self.db.ex("DELETE FROM attempts WHERE kind='lesson' AND topic LIKE ?", (pattern,))
        self.db.ex("DELETE FROM items WHERE kind='lesson' AND topic LIKE ?", (pattern,))
        self.db.ex("DELETE FROM lesson_pages WHERE lesson_id=?", (lid,))
        self.db.ex("DELETE FROM lessons WHERE id=?", (lid,))
        shutil.rmtree(os.path.join(self.root, str(int(lid))), ignore_errors=True)
        return {"ok": True}

    # ------------------------------------------------------------ analyse (seul envoi d'images)
    def analyze(self, lid, page_id=None):
        self.c._require_ai()
        L = self._row(lid)
        pages = self._pages(lid, with_file=True)
        if not pages:
            raise _api_error(400, "Ajoutez au moins une page avant l'analyse.")
        base = L["analysis"]
        reanalyse = False
        if page_id:
            targets = [p for p in pages if p["id"] == int(page_id)]
            if not targets:
                raise _api_error(404, "Page introuvable.")
            reanalyse = bool(base)
        elif base:
            targets = [p for p in pages if not p["analyzed"]]
            if not targets:
                raise _api_error(400, "Toutes les pages ont déjà été analysées.")
        else:
            targets = pages
        chunks, cur, size = [], [], 0
        for p in targets:
            if cur and size + p["bytes"] > MAX_REQUEST_IMAGE_BYTES:
                chunks.append(cur)
                cur, size = [], 0
            cur.append(p)
            size += p["bytes"]
        chunks.append(cur)
        analysis = base
        log = L["log"] or []
        for chunk in chunks:
            parts = []
            for p in chunk:
                with open(os.path.join(self.root, str(int(lid)), p["file"]), "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("ascii")
                parts.append({"text": f"Page {p['ord']}:"})
                parts.append({"inline_data": {"mime_type": p["mime"], "data": b64}})
            parts.append({"text": LP.analysis_prompt([p["ord"] for p in chunk], base=analysis,
                                                      reanalyse=reanalyse and analysis is base)})
            data = self.c.ai.generate_json(LP.SYSTEM_ANALYST, [{"role": "user", "parts": parts}], LP.ANALYSIS_SCHEMA,
                                           temperature=0.1, max_tokens=16384, timeout=150)
            analysis = self._clean_analysis(data, previous=analysis)
            for p in chunk:
                self.db.ex("UPDATE lesson_pages SET analyzed=1 WHERE id=?", (p["id"],))
            log.append({"ts": utc_now(), "action": "réanalyse" if reanalyse else ("ajout" if base else "analyse"),
                        "pages": [p["ord"] for p in chunk], "images_sent": len(chunk), "model": self.c.ai.last_model})
        fields = {"analysis": analysis, "log": log[-50:]}
        if L["status"] in ("draft", "review") or not (L["analysis"] or {}).get("validated"):
            fields["status"] = "review"
        if L["title"] in ("", "Nouveau cours") and analysis.get("title"):
            fields["title"] = analysis["title"][:120]
        self._save(lid, **fields)
        return self.get(lid)

    def _clean_analysis(self, data, previous=None):
        if not isinstance(data, dict):
            raise GeminiError("bad_response", "analysis not an object")
        a = {
            "is_english_lesson": bool(data.get("is_english_lesson", True)),
            "title": _s(data.get("title"), 160), "subject_fr": _s(data.get("subject_fr"), 200),
            "summary_fr": _s(data.get("summary_fr"), 1500),
            "pages": [], "notions": [], "tables": [], "vocabulary": [],
            "course_exercises": _str_list(data.get("course_exercises"), 20, 600),
            "teacher_notes": _str_list(data.get("teacher_notes"), 20, 400),
            "expectations": [], "unreadable": [], "additions": [],
            "expectations_clarity": data.get("expectations_clarity") if data.get("expectations_clarity") in (
                "clear", "partial", "unclear") else "partial",
            "expectations_note_fr": _s(data.get("expectations_note_fr"), 800),
            "validated": False,
        }
        for p in data.get("pages") or []:
            if isinstance(p, dict):
                a["pages"].append({"page": int(p.get("page") or 0), "legibility": p.get("legibility") if p.get(
                    "legibility") in ("good", "partial", "poor") else "partial", "content_fr": _s(p.get("content_fr"), 600),
                    "orientation_note_fr": _orientation_note(p.get("orientation_note_fr"))})
        seen = set()
        for i, n in enumerate(data.get("notions") or []):
            if not isinstance(n, dict) or not _s(n.get("name")):
                continue
            nid = _s(n.get("id"), 12) or f"n{i + 1}"
            nid = "".join(ch for ch in nid if ch.isalnum() or ch == "_") or f"n{i + 1}"
            while nid in seen:
                nid += "b"
            seen.add(nid)
            a["notions"].append({
                "id": nid, "name": _s(n.get("name"), 160), "rule_fr": _s(n.get("rule_fr"), 2500),
                "forms": _str_list(n.get("forms"), 20, 200), "examples": _str_list(n.get("examples"), 15, 300),
                "exceptions": _str_list(n.get("exceptions"), 15, 300),
                "source_pages": [int(x) for x in (n.get("source_pages") or []) if isinstance(x, (int, float))][:10],
                "from_handwriting": bool(n.get("from_handwriting")),
            })
            if len(a["notions"]) >= 15:
                break
        for t in data.get("tables") or []:
            if isinstance(t, dict):
                rows = [_str_list(r.get("cells"), 10, 120) for r in (t.get("rows") or []) if isinstance(r, dict)]
                a["tables"].append({"title": _s(t.get("title"), 160), "headers": _str_list(t.get("headers"), 10, 120),
                                    "rows": [r for r in rows if r][:30]})
        for v in data.get("vocabulary") or []:
            if isinstance(v, dict) and _s(v.get("en")):
                a["vocabulary"].append({"en": _s(v.get("en"), 120), "fr": _s(v.get("fr"), 160)})
        for e in data.get("expectations") or []:
            if isinstance(e, dict) and _s(e.get("text_fr")):
                a["expectations"].append({
                    "skill": e.get("skill") if e.get("skill") in LP.EXPECT_SKILLS else "know",
                    "text_fr": _s(e.get("text_fr"), 400),
                    "basis": "explicit" if e.get("basis") == "explicit" else "inferred",
                    "evidence_fr": _s(e.get("evidence_fr"), 300)})
        for u in data.get("unreadable") or []:
            if isinstance(u, dict) and (_s(u.get("location_fr")) or _s(u.get("impact_fr"))):
                a["unreadable"].append({"page": int(u.get("page") or 0), "location_fr": _s(u.get("location_fr"), 300),
                                        "impact_fr": _s(u.get("impact_fr"), 300)})
        for ad in data.get("additions") or []:
            if isinstance(ad, dict) and _s(ad.get("text_fr")):
                a["additions"].append({"text_fr": _s(ad.get("text_fr"), 600), "reason_fr": _s(ad.get("reason_fr"), 300)})
        a["vocabulary"] = a["vocabulary"][:60]
        a["expectations"] = a["expectations"][:25]
        if not a["notions"] and a["is_english_lesson"]:
            raise GeminiError("bad_response", "no notion detected")
        return a

    # ------------------------------------------------------------ vérification et objectif
    def save_review(self, lid, body):
        L = self._row(lid)
        cur = L["analysis"]
        if not cur:
            raise _api_error(400, "Le cours n'a pas encore été analysé.")
        a = dict(cur)
        a["title"] = _s(body.get("title"), 160) or cur.get("title") or L["title"]
        a["summary_fr"] = _s(body.get("summary_fr", cur.get("summary_fr")), 1500)
        notions, seen = [], set()
        for i, n in enumerate(body.get("notions") or []):
            if not isinstance(n, dict) or not _s(n.get("name")):
                continue
            nid = _s(n.get("id"), 12)
            if not nid or nid in seen:
                nid = f"u{uuid.uuid4().hex[:5]}"
            seen.add(nid)
            notions.append({
                "id": nid, "name": _s(n.get("name"), 160), "rule_fr": _s(n.get("rule_fr"), 2500),
                "forms": _str_list(n.get("forms"), 20, 200), "examples": _str_list(n.get("examples"), 15, 300),
                "exceptions": _str_list(n.get("exceptions"), 15, 300),
                "source_pages": [int(x) for x in (n.get("source_pages") or []) if isinstance(x, (int, float))][:10],
                "from_handwriting": bool(n.get("from_handwriting")), "user_added": bool(n.get("user_added")),
            })
        if not notions:
            raise _api_error(400, "Gardez au moins une notion à travailler.")
        a["notions"] = notions[:20]
        exps = []
        for e in body.get("expectations") or []:
            if isinstance(e, dict) and _s(e.get("text_fr")):
                exps.append({"skill": e.get("skill") if e.get("skill") in LP.EXPECT_SKILLS else "know",
                             "text_fr": _s(e.get("text_fr"), 400),
                             "basis": e.get("basis") if e.get("basis") in ("explicit", "inferred", "learner") else "learner",
                             "evidence_fr": _s(e.get("evidence_fr"), 300)})
        a["expectations"] = exps[:30]
        if "additions" in body:  # l'apprenant peut écarter les compléments de Gemini
            a["additions"] = [ad for ad in (body.get("additions") or []) if isinstance(ad, dict) and _s(ad.get("text_fr"))][:20]
        a["validated"] = True
        a["validated_at"] = utc_now()
        fields = {"analysis": a, "title": a["title"][:120]}
        if L["status"] in ("draft", "review"):
            fields["status"] = "goal"
        self._save(lid, **fields)
        return self.get(lid)

    def set_goal(self, lid, body):
        L = self._row(lid)
        if not (L["analysis"] or {}).get("validated"):
            raise _api_error(400, "Vérifiez d'abord le cours détecté.")
        level = body.get("level")
        if level not in LEVELS:
            raise _api_error(400, "Choisissez un niveau de langue (A1 à C2).")
        preset = body.get("preset") if body.get("preset") in OBJECTIVE_PRESETS else ""
        objective = _s(body.get("objective"), 600) or OBJECTIVE_PRESETS.get(preset, "")
        minutes = body.get("minutes")
        try:
            minutes = int(minutes) if minutes not in (None, "", 0, "0") else None
        except (TypeError, ValueError):
            minutes = None
        if minutes is not None:
            minutes = max(10, min(minutes, 600))
        goal = {"level": level, "preset": preset, "objective": objective,
                "teacher_oral": _s(body.get("teacher_oral"), 1500), "test_scope": _s(body.get("test_scope"), 1500),
                "teacher_emphasis": _s(body.get("teacher_emphasis"), 1500), "minutes": minutes, "set_at": utc_now()}
        self._save(lid, goal=goal)
        return self.get(lid)

    # ------------------------------------------------------------ parcours
    @staticmethod
    def _budget(goal):
        m = goal.get("minutes")
        if not m:
            return 30, 12
        total = max(14, min(70, int(m / 1.4)))
        final = 10 if total < 24 else 12 if total < 45 else 14
        return max(8, total - final), final

    def generate_plan(self, lid):
        self.c._require_ai()
        L = self._row(lid)
        a, goal = L["analysis"], L["goal"]
        if not (a or {}).get("validated"):
            raise _api_error(400, "Vérifiez d'abord le cours détecté.")
        if not goal:
            raise _api_error(400, "Définissez d'abord votre objectif.")
        budget, final_count = self._budget(goal)
        data = self.c.ai.generate_json(LP.SYSTEM_TEACHER, LP.plan_prompt(a, goal, budget), LP.PLAN_SCHEMA,
                                       temperature=0.4, max_tokens=6000, timeout=90)
        notion_ids = [n["id"] for n in a["notions"]]
        steps = []
        for s in (data.get("steps") or [])[:6]:
            if not isinstance(s, dict) or not _s(s.get("title_fr")):
                continue
            kind = s.get("kind") if s.get("kind") in LP.STEP_KINDS else "practice"
            fmts = [f for f in (s.get("formats") or []) if f in LP.LESSON_FORMATS][:4] or ["gap", "mcq"]
            steps.append(self._new_step(
                _s(s.get("title_fr"), 120), _s(s.get("aim_fr"), 300), kind,
                [n for n in (s.get("notions") or []) if n in notion_ids] or notion_ids, list(dict.fromkeys(fmts)),
                max(1, min(3, int(s.get("difficulty") or 2))), max(4, min(10, int(s.get("count") or 6)))))
        if not steps:
            raise GeminiError("bad_response", "empty plan")
        steps.append(self._final_step(notion_ids, final_count, 1))
        plan = {"objective_fr": _s(data.get("objective_fr"), 400) or goal.get("objective"),
                "warnings_fr": _str_list(data.get("warnings_fr"), 8, 400), "steps": steps, "round": 1,
                "created": utc_now()}
        self._save(lid, plan=plan, current_step=0, result=None, status="learning")
        return self.get(lid)

    @staticmethod
    def _new_step(title, aim, kind, notions, formats, difficulty, count, remedial=False):
        return {"id": uuid.uuid4().hex[:8], "title_fr": title, "aim_fr": aim, "kind": kind, "notions": notions,
                "formats": formats, "difficulty": difficulty, "count": count, "status": "todo", "items": [],
                "score": None, "intro_fr": "", "remedial": remedial, "final": False}

    def _final_step(self, notion_ids, count, rnd):
        s = self._new_step("Évaluation finale" + (f" ({rnd}e tentative)" if rnd > 1 else ""),
                           "Vérifier que toutes les notions du cours sont maîtrisées, sans aide.", "mixed",
                           notion_ids, list(LP.LESSON_FORMATS), 3, count)
        s["final"] = True
        s["round"] = rnd
        return s

    def _public_item(self, iid, ex, level, final, notions):
        opts = list(ex.get("options") or [])
        if ex.get("format") == "mcq":
            random.shuffle(opts)
        fmt = ex.get("format", "gap")
        n = notions.get(ex.get("notion_id")) or {}
        return {"id": iid, "kind": "lesson", "format": fmt, "format_label": LP.LESSON_FORMATS.get(fmt, (fmt,))[0],
                "instruction": ex.get("instruction", ""), "prompt": ex.get("prompt", ""), "options": opts,
                "topic": ex.get("notion_id"), "topic_title": "Évaluation finale" if final else n.get("name", ""),
                "level": level, "open": fmt not in LP.CLOSED_FORMATS, "long": fmt in LP.LONG_FORMATS,
                "difficulty": ex.get("difficulty", 2)}

    def start_step(self, lid, idx, regenerate=False):
        L = self._row(lid)
        plan = L["plan"]
        if not plan:
            raise _api_error(400, "Générez d'abord votre parcours.")
        steps = plan["steps"]
        if not 0 <= idx < len(steps):
            raise _api_error(404, "Étape introuvable.")
        if any(s["status"] != "done" for s in steps[:idx]):
            raise _api_error(400, "Terminez d'abord les étapes précédentes.")
        step = steps[idx]
        a, goal = L["analysis"], L["goal"]
        notions = self._notion_map(a)
        if not step["items"] or regenerate:
            self.c._require_ai()
            avoid = [r["prompt"] for r in self.db.q(
                "SELECT DISTINCT a.prompt FROM attempts a WHERE a.kind='lesson' AND a.topic LIKE ? ORDER BY a.id DESC "
                "LIMIT 40", (f"lesson:{int(lid)}:%",)) if r["prompt"]]
            stats = self.notion_stats(lid, L)
            mastery = {k: {"score": v["mastery"], "mistakes": v["mistakes"][:3]} for k, v in stats.items() if v["n"]}
            data = self.c.ai.generate_json(
                LP.SYSTEM_TEACHER, LP.step_prompt(a, goal, step, idx + 1, len(steps), mastery, avoid, final=step["final"]),
                LP.STEP_SCHEMA, temperature=0.7, max_tokens=12000, timeout=120)
            items = []
            for ex in (data.get("exercises") or [])[:16]:
                ex = self._clean_exercise(ex, step, notions)
                if not ex:
                    continue
                iid = "ls:" + uuid.uuid4().hex[:12]
                ex.update({"lesson_id": int(lid), "step_id": step["id"]})
                self.db.save_item(iid, "lesson", f"lesson:{int(lid)}:{ex['notion_id']}", ex["format"], goal["level"],
                                  "lesson", ex)
                items.append(iid)
            if len(items) < 3:
                raise GeminiError("bad_response", "too few valid exercises")
            step.update({"items": items, "intro_fr": _s(data.get("intro_fr"), 1500), "status": "in_progress",
                         "score": None, "generated_at": utc_now()})
            if step["final"]:
                step["coverage"] = self._final_coverage(items, notions)
            self._save(lid, plan=plan, current_step=idx)
        payloads = [(i, self.db.get_item(i)) for i in step["items"]]
        latest = self._latest(step["items"])
        pub = [self._public_item(i, r["payload"], r["level"], step["final"], notions) | {"answered": i in latest}
               for i, r in payloads if r]
        cards = [notions[n] for n in step["notions"] if n in notions] if not step["final"] else []
        return {"step": self._public_step(step, idx), "items": pub, "notions": cards, "lesson_title": L["title"],
                "coverage": step.get("coverage")}

    def _clean_exercise(self, ex, step, notions):
        if not isinstance(ex, dict) or ex.get("format") not in LP.LESSON_FORMATS:
            return None
        out = {k: _s(ex.get(k), 1500) for k in ("format", "instruction", "prompt", "answer", "explanation_fr",
                                                 "extra_example", "grading_focus")}
        if not out["prompt"] or not out["answer"]:
            return None
        out["accepted_answers"] = _str_list(ex.get("accepted_answers"), 12, 400)
        out["options"] = _str_list(ex.get("options"), 6, 300) if out["format"] == "mcq" else []
        if out["format"] == "mcq":
            if len(out["options"]) < 2:
                return None
            if evaluate.basic_norm(out["answer"]) not in [evaluate.basic_norm(o) for o in out["options"]]:
                out["options"].append(out["answer"])
            out["options"] = list(dict.fromkeys(out["options"]))
        nid = ex.get("notion_id")
        out["notion_id"] = nid if nid in notions else (step["notions"][0] if step["notions"] else next(iter(notions), "n1"))
        out["skill"] = ex.get("skill") if ex.get("skill") in LP.SKILLS else "apply"
        try:
            out["difficulty"] = max(1, min(3, int(ex.get("difficulty") or step.get("difficulty") or 2)))
        except (TypeError, ValueError):
            out["difficulty"] = 2
        return out

    def _final_coverage(self, items, notions):
        rows = [self.db.get_item(i)["payload"] for i in items]
        tested = {r["notion_id"] for r in rows}
        return {"missing": [notions[n]["name"] for n in notions if n not in tested],
                "production": sum(1 for r in rows if self._is_production(r)),
                "hard": sum(1 for r in rows if r.get("difficulty") == 3), "total": len(rows)}

    @staticmethod
    def _is_production(p):
        return p.get("format") in LP.PRODUCTION_FORMATS or p.get("skill") == "produce"

    # ------------------------------------------------------------ correction
    def check(self, lid, item_id, answer, session_id=None):
        L = self._row(lid)
        row = self.db.get_item(str(item_id))
        if not row or row["kind"] != "lesson" or (row["payload"] or {}).get("lesson_id") != int(lid):
            raise _api_error(404, "Exercice introuvable.")
        it = row["payload"]
        answer = (answer or "").strip()[:1500]
        notion = self._notion_map(L["analysis"]).get(it.get("notion_id"))
        fmt = it.get("format")
        method, feedback, corrected, ai_error, rework = "local", "", "", None, ""
        confidence, uncertain = "high", False
        if not answer:
            correct, etype = False, "empty"
        elif fmt == "mcq":
            correct = evaluate.basic_norm(answer) == evaluate.basic_norm(it.get("answer", ""))
            etype = "none" if correct else "wrong_choice"
        elif evaluate.check_local(it, answer) is True:
            correct, etype = True, "none"
        else:
            correct, etype = None, None
            if self.c.config.api_key():
                try:
                    ev = self.c.ai.generate_json(LP.SYSTEM_GRADER, LP.eval_prompt(it, answer, notion, row["level"]),
                                                 LP.EVAL_SCHEMA, temperature=0.1, max_tokens=1200)
                    correct = bool(ev.get("correct"))
                    etype = ev.get("error_type") if ev.get("error_type") in ERROR_LABELS else ("none" if correct else "grammar")
                    confidence = ev.get("confidence") if ev.get("confidence") in ("high", "medium", "low") else "medium"
                    feedback = _s(ev.get("feedback_fr"), 1500)
                    corrected = _s(ev.get("corrected_answer"), 1500)
                    rework = _s(ev.get("rework_fr"), 300)
                    method = "ai"
                    # Cohérence : une erreur de grammaire/sens n'est jamais « correcte », et inversement.
                    if etype in ("grammar", "meaning", "incomplete", "off_task") and correct:
                        correct, confidence = False, "low"
                    if etype in ("none", "unnatural", "spelling") and not correct:
                        etype, confidence = "grammar", "low"
                    uncertain = confidence == "low"
                except GeminiError as e:
                    ai_error = e.to_dict()
            if correct is None:
                correct, etype, method, uncertain = False, "grammar", "uncertain", True
        score = ERROR_SCORES.get(etype, 1.0) if correct else 0.0
        if not correct and not rework and notion:
            rework = notion.get("name", "")
        xp = 10 if correct else 2
        stored_fb = json.dumps({"fr": feedback, "type": etype, "confidence": confidence}, ensure_ascii=False)
        aid = self.db.ex(
            "INSERT INTO attempts(item_id, kind, topic, level, format, correct, score, user_answer, expected, prompt, "
            "feedback, ts, day, session_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (item_id, "lesson", f"lesson:{int(lid)}:{it.get('notion_id')}", row["level"], fmt, 1 if correct else 0,
             score, answer, it.get("answer"), it.get("prompt"), stored_fb, utc_now(), today(), session_id))
        self.c._xp(xp)
        self.c._bump_session(session_id, correct, xp)
        return {
            "attempt_id": aid, "correct": bool(correct), "method": method, "answer": it.get("answer"),
            "accepted": it.get("accepted_answers") or [], "explanation_fr": it.get("explanation_fr", ""),
            "extra_example": it.get("extra_example", ""), "feedback_fr": feedback, "corrected_answer": corrected,
            "ai_error": ai_error, "xp": xp, "score": score, "error_type": etype,
            "error_label": ERROR_LABELS.get(etype, ""), "confidence": confidence, "uncertain": uncertain,
            "rework_fr": rework if not correct else "", "notion": (notion or {}).get("name", ""),
        }

    # ------------------------------------------------------------ résultats et adaptation
    def _latest(self, item_ids):
        if not item_ids:
            return {}
        marks = ",".join("?" * len(item_ids))
        out = {}
        for r in self.db.q(f"SELECT item_id, score, correct, user_answer, feedback, id FROM attempts "
                           f"WHERE item_id IN ({marks}) ORDER BY id", tuple(item_ids)):
            out[r["item_id"]] = r
        return out

    def notion_stats(self, lid, L=None):
        L = L or self._row(lid)
        notions = self._notion_map(L["analysis"])
        out = {nid: {"name": n["name"], "mastery": None, "n": 0, "mistakes": []} for nid, n in notions.items()}
        rows = self.db.q("SELECT topic, score, correct, prompt, user_answer, expected, feedback FROM attempts "
                         "WHERE kind='lesson' AND topic LIKE ? ORDER BY id DESC LIMIT 400", (f"lesson:{int(lid)}:%",))
        acc = {}
        for r in rows:
            nid = r["topic"].split(":", 2)[2]
            if nid not in out:
                continue
            a = acc.setdefault(nid, [0.0, 0.0, 0])
            w = 0.9 ** a[2]
            a[0] += w * (r["score"] or 0)
            a[1] += w
            a[2] += 1
            if not r["correct"] and len(out[nid]["mistakes"]) < 4 and r["user_answer"]:
                out[nid]["mistakes"].append({"prompt": r["prompt"], "answer": r["user_answer"], "expected": r["expected"]})
        for nid, (num, den, n) in acc.items():
            out[nid]["n"] = n
            out[nid]["mastery"] = round((num / den * n + 0.5) / (n + 1), 3)  # prudence quand peu de données
        return out

    def finish_step(self, lid, idx):
        L = self._row(lid)
        plan = L["plan"]
        if not plan or not 0 <= idx < len(plan["steps"]):
            raise _api_error(404, "Étape introuvable.")
        step = plan["steps"][idx]
        latest = self._latest(step["items"])
        if not latest:
            raise _api_error(400, "Répondez d'abord aux exercices de l'étape.")
        per = {}
        total = 0.0
        for iid in step["items"]:
            row = self.db.get_item(iid)
            s = (latest.get(iid) or {}).get("score") or 0.0
            total += s
            nid = row["payload"].get("notion_id")
            per.setdefault(nid, []).append(s)
        score = total / len(step["items"])
        notions = self._notion_map(L["analysis"])
        step.update({"status": "done", "score": round(score, 3), "completed_at": utc_now(),
                     "per_notion": {k: round(sum(v) / len(v), 3) for k, v in per.items()}})
        messages = []
        if step["final"]:
            result = self._assess(L, plan, step)
            self._save(lid, plan=plan, result=result, status="done" if result["achieved"] else "revise",
                       current_step=idx)
            return {"lesson": self.get(lid), "messages": [], "result": result}
        later = [s for s in plan["steps"][idx + 1:] if s["status"] != "done"]
        if score >= 0.85 and not step["remedial"]:
            raised = False
            for s in later:
                if not s["final"] and not s["items"] and s["difficulty"] < 3:
                    s["difficulty"] += 1
                    raised = True
            if raised:
                messages.append("Très bonne étape : la difficulté des étapes suivantes augmente.")
        weak = [n for n, v in per.items() if len(v) >= 2 and sum(v) / len(v) < 0.6 and n in notions]
        insert = []
        for n in weak:
            done_rem = sum(1 for s in plan["steps"] if s.get("remedial") and n in s["notions"])
            if done_rem < MAX_REMEDIATION_PER_NOTION:
                insert.append(n)
        if insert and len(plan["steps"]) < MAX_STEPS:
            names = ", ".join(notions[n]["name"] for n in insert)
            fmts = list(dict.fromkeys([f for f in step["formats"] if f != "mcq"] + ["gap", "correct"]))[:3]
            rem = self._new_step(f"Retravailler : {names}"[:120],
                                 "Revoir la règle autrement et s'entraîner sur les erreurs commises.", "practice",
                                 insert, fmts, max(1, step["difficulty"] - 1), 6, remedial=True)
            plan["steps"].insert(idx + 1, rem)
            messages.append(f"Notion(s) à consolider : {names}. Une étape de remédiation a été ajoutée, avec une "
                            "nouvelle explication et des exercices ciblés.")
        elif weak:
            messages.append("Certaines notions restent fragiles : vous pourrez les retravailler après l'évaluation finale.")
        if score < 0.5 and not insert:
            messages.append("Résultat encore fragile : vous pouvez refaire cette étape avec de nouveaux exercices.")
        self._save(lid, plan=plan, current_step=min(idx + 1, len(plan["steps"]) - 1))
        return {"lesson": self.get(lid), "messages": messages, "result": None}

    def _assess(self, L, plan, step):
        notions = self._notion_map(L["analysis"])
        latest = self._latest(step["items"])
        rows = []
        for iid in step["items"]:
            p = self.db.get_item(iid)["payload"]
            a = latest.get(iid)
            rows.append({"score": (a or {}).get("score") or 0.0, "answered": a is not None, "d": p.get("difficulty", 2),
                         "notion": p.get("notion_id"), "production": self._is_production(p)})
        mean = lambda v: (sum(v) / len(v)) if v else None  # noqa: E731
        wsum = sum(DIFF_WEIGHT.get(r["d"], 1.5) for r in rows)
        weighted = sum(DIFF_WEIGHT.get(r["d"], 1.5) * r["score"] for r in rows) / wsum if wsum else 0.0
        per = {}
        for r in rows:
            per.setdefault(r["notion"], []).append(r["score"])
        per_notion = [{"id": n, "name": notions.get(n, {}).get("name", n), "score": round(mean(v), 3), "n": len(v)}
                      for n, v in per.items()]
        per_notion.sort(key=lambda x: x["score"])
        missing = [notions[n]["name"] for n in notions if n not in per]
        prod = mean([r["score"] for r in rows if r["production"]])
        hard = mean([r["score"] for r in rows if r["d"] == 3])
        answered = sum(1 for r in rows if r["answered"])
        weakest = per_notion[0] if per_notion else None
        T = FINAL_THRESHOLDS

        def crit(cid, label, value, threshold, detail="", pct=True):
            ok = value is not None and value >= threshold
            return {"id": cid, "label": label, "value": value, "threshold": threshold, "ok": ok, "pct": pct,
                    "detail": detail if value is not None else "non évalué : aucun exercice de ce type dans le test"}
        criteria = [
            crit("weighted", "Score pondéré par la difficulté (niveau 3 compte double)", round(weighted, 3),
                 T["weighted"]),
            crit("notions", "Chaque notion évaluée réussie à 60 % au moins",
                 weakest["score"] if weakest else None, T["notion"],
                 f"notion la plus faible : {weakest['name']}" if weakest else ""),
            crit("coverage", "Toutes les notions du cours évaluées", 0 if missing else 1, 1,
                 ("non évaluées : " + ", ".join(missing)) if missing else "", pct=False),
            crit("production", "Production (traductions vers l'anglais, phrases, situations)",
                 None if prod is None else round(prod, 3), T["production"]),
            crit("hard", "Exercices difficiles (niveau 3)", None if hard is None else round(hard, 3), T["hard"]),
            crit("answered", f"Au moins {T['answered']} exercices traités", answered, T["answered"], pct=False),
        ]
        achieved = all(c["ok"] for c in criteria)
        target = (L["goal"] or {}).get("level", "B1")
        ti = LEVELS.index(target) if target in LEVELS else 2
        if achieved:
            estimated, verdict = target, "Objectif atteint"
        elif weighted >= 0.6 and (weakest is None or weakest["score"] >= 0.4):
            estimated, verdict = (LEVELS[ti - 1] if ti > 0 else None), "Proche de l'objectif"
        else:
            estimated, verdict = None, "Objectif pas encore atteint"
        recurring = self._recurring(L["id"], notions)
        prev = [h for h in (L["result"] or {}).get("history", [])] if L["result"] else []
        prev.append({"round": step.get("round", 1), "weighted": round(weighted, 3), "achieved": achieved, "ts": utc_now()})
        return {
            "achieved": achieved, "verdict": verdict, "target": target, "estimated": estimated,
            "weighted": round(weighted, 3), "raw": round(mean([r["score"] for r in rows]) or 0, 3),
            "criteria": criteria, "per_notion": per_notion,
            "mastered": [p["name"] for p in per_notion if p["score"] >= 0.75],
            "fragile": [p["name"] for p in per_notion if 0.5 <= p["score"] < 0.75],
            "not_acquired": [p["name"] for p in per_notion if p["score"] < 0.5],
            "recurring": recurring, "answered": answered, "total": len(rows), "round": step.get("round", 1),
            "history": prev[-10:], "ts": utc_now(),
            "method_fr": ("Le niveau est estimé par l'application, pas par l'IA : l'objectif n'est validé que si tous "
                          "les critères sont remplis. Il s'agit de votre maîtrise de cette leçon avec des exercices "
                          f"rédigés au niveau de langue {target}, et non d'une certification de votre niveau global."),
        }

    def _recurring(self, lid, notions):
        rows = self.db.q("SELECT topic, prompt, user_answer, expected, feedback FROM attempts WHERE kind='lesson' AND "
                         "topic LIKE ? AND correct=0 AND user_answer!='' ORDER BY id DESC LIMIT 200",
                         (f"lesson:{int(lid)}:%",))
        groups = {}
        for r in rows:
            nid = r["topic"].split(":", 2)[2]
            fb = _loads(r["feedback"], {}) if (r["feedback"] or "").startswith("{") else {}
            et = fb.get("type") or "grammar"
            g = groups.setdefault((nid, et), {"notion": notions.get(nid, {}).get("name", nid),
                                              "type": ERROR_LABELS.get(et, et), "count": 0, "examples": []})
            g["count"] += 1
            if len(g["examples"]) < 2:
                g["examples"].append({"answer": r["user_answer"], "expected": r["expected"]})
        out = [g for g in groups.values() if g["count"] >= 2]
        out.sort(key=lambda g: -g["count"])
        return out[:6]

    def revision(self, lid):
        L = self._row(lid)
        plan, res = L["plan"], L["result"]
        if not plan or not res:
            raise _api_error(400, "Passez d'abord l'évaluation finale.")
        notions = self._notion_map(L["analysis"])
        weak = [p["id"] for p in res.get("per_notion", []) if p["score"] < 0.75 and p["id"] in notions]
        weak += [n for n in notions if n not in {p["id"] for p in res.get("per_notion", [])}]
        if not weak:
            weak = list(notions)
        start = len(plan["steps"])
        for i in range(0, len(weak), 3):
            group = weak[i:i + 3]
            names = ", ".join(notions[n]["name"] for n in group)
            plan["steps"].append(self._new_step(f"Révision ciblée : {names}"[:120],
                                                "Retravailler les notions encore fragiles avant de repasser le test.",
                                                "practice", group, ["gap", "correct", "translate_fr_en", "situation"],
                                                2, 7, remedial=True))
        rnd = (plan.get("round") or 1) + 1
        plan["round"] = rnd
        plan["steps"].append(self._final_step(list(notions), self._budget(L["goal"] or {})[1], rnd))
        self._save(lid, plan=plan, status="learning", current_step=start)
        return self.get(lid)

    def restart(self, lid):
        L = self._row(lid)
        plan = L["plan"]
        if not plan:
            raise _api_error(400, "Aucun parcours à recommencer.")
        base = [s for s in plan["steps"] if not s.get("remedial") and not s.get("final")]
        notion_ids = list(self._notion_map(L["analysis"]))
        for s in base:
            s.update({"status": "todo", "items": [], "score": None, "intro_fr": "", "per_notion": None})
        plan["steps"] = base + [self._final_step(notion_ids, self._budget(L["goal"] or {})[1], 1)]
        plan["round"] = 1
        self._save(lid, plan=plan, status="learning", current_step=0, result=None)
        return self.get(lid)

    def reset_files(self, backup_dir):
        """Réinitialisation : les images sont déplacées dans les sauvegardes (jamais supprimées)."""
        if os.path.isdir(self.root) and os.listdir(self.root):
            os.makedirs(backup_dir, exist_ok=True)
            shutil.move(self.root, os.path.join(backup_dir, f"lessons-avant-reinitialisation-{uuid.uuid4().hex[:6]}"))
