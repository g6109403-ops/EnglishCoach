"""Tests de la rubrique « Mes cours » (faux serveur Gemini : aucun appel réel, aucune vraie clé, aucune vraie photo)."""
import base64
import http.client
import json
import os
import shutil
import sqlite3
import struct
import sys
import tempfile
import unittest
import zlib

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import db as dbmod  # noqa: E402
from app import lessons as L  # noqa: E402
from app.core import ApiError, Coach  # noqa: E402
from app.gemini import GeminiError  # noqa: E402
from app.server import make_server  # noqa: E402
import fake_gemini  # noqa: E402

GOOD_KEY = "AIzaGOOD_test_key_0123456789"


def png(w=420, h=560, marker=b""):
    """Petite image PNG valide (niveaux de gris) ; `marker` est glissé dans un bloc tEXt lu par le faux Gemini."""
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\xf0" * w for _ in range(h))
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
    if marker:
        out += chunk(b"tEXt", b"Comment\x00" + marker)
    return out + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def b64(data):
    return {"data": base64.b64encode(data).decode("ascii"), "name": "page.png"}


class LessonBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = fake_gemini.start()
        cls.url = f"http://127.0.0.1:{cls.fake.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        cls.fake.server_close()

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.c = Coach(self.dir, gemini_base_url=self.url, backup=False)
        self.c.config.set_api_key(GOOD_KEY)
        self.S = self.c.lessons

    def tearDown(self):
        self.c.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def new_lesson(self, markers=(b"",)):
        lid = self.S.create("")["id"]
        for m in markers:
            self.S.add_page(lid, b64(png(marker=m)))
        return lid

    def ready_lesson(self, markers=(b"",), level="B1"):
        lid = self.new_lesson(markers)
        a = self.S.analyze(lid)["analysis"]
        self.S.save_review(lid, {"title": a["title"], "notions": a["notions"], "expectations": a["expectations"]})
        self.S.set_goal(lid, {"level": level, "preset": "exam"})
        self.S.generate_plan(lid)
        return lid

    def answer_step(self, lid, idx, decide):
        """decide(payload) -> réponse ; renvoie le résultat de finish_step."""
        d = self.S.start_step(lid, idx)
        for it in d["items"]:
            p = self.c.db.get_item(it["id"])["payload"]
            self.S.check(lid, it["id"], decide(p))
        return self.S.finish_step(lid, idx)


class ImageTests(LessonBase):
    def test_validation_and_limits(self):
        lid = self.S.create("Test")["id"]
        with self.assertRaises(ApiError) as cm:
            self.S.add_page(lid, b64(b"GIF89a" + b"\x00" * 500))
        self.assertEqual(cm.exception.status, 415)
        with self.assertRaises(ApiError) as cm:
            self.S.add_page(lid, b64(png(100, 80)))
        self.assertIn("trop petite", cm.exception.message)
        with self.assertRaises(ApiError) as cm:
            self.S.add_page(lid, b64(b"\xff\xd8\xff" + b"\x00" * (L.MAX_IMAGE_BYTES + 10)))
        self.assertEqual(cm.exception.status, 413)
        with self.assertRaises(ApiError):
            self.S.add_page(lid, {"data": "!!pas du base64!!"})
        for _ in range(L.MAX_PAGES):
            self.S.add_page(lid, b64(png()))
        with self.assertRaises(ApiError) as cm:
            self.S.add_page(lid, b64(png()))
        self.assertIn("10 pages", cm.exception.message)

    def test_sniff_and_dimensions(self):
        self.assertEqual(L.image_size(png(640, 480), "image/png"), (640, 480))
        jpeg = (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
                b"\xff\xc0\x00\x11\x08\x03\x20\x02\x58\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01")
        self.assertEqual(L.sniff_image(jpeg)[0], "image/jpeg")
        self.assertEqual(L.image_size(jpeg, "image/jpeg"), (600, 800))
        webp = b"RIFF\x00\x00\x00\x00WEBPVP8X\x0a\x00\x00\x00\x00\x00\x00\x00" + (1199).to_bytes(3, "little") + (899).to_bytes(3, "little")
        self.assertEqual(L.sniff_image(webp)[0], "image/webp")
        self.assertEqual(L.image_size(webp, "image/webp"), (1200, 900))

    def test_pages_order_replace_delete(self):
        lid = self.S.create("Pages")["id"]
        for m in (b"A", b"B", b"C"):
            self.S.add_page(lid, b64(png(marker=m)))
        pages = self.S.get(lid)["pages"]
        ids = [p["id"] for p in pages]
        self.assertEqual([p["ord"] for p in pages], [1, 2, 3])
        out = self.S.reorder(lid, [ids[2], ids[0], ids[1]])
        self.assertEqual([p["id"] for p in out["pages"]], [ids[2], ids[0], ids[1]])
        with self.assertRaises(ApiError):
            self.S.reorder(lid, [ids[0]])
        old = self.c.db.one("SELECT file FROM lesson_pages WHERE id=?", (ids[0],))["file"]
        self.S.replace_page(lid, ids[0], b64(png(500, 700, b"NEW")))
        new = self.c.db.one("SELECT file, width FROM lesson_pages WHERE id=?", (ids[0],))
        self.assertNotEqual(old, new["file"])
        self.assertEqual(new["width"], 500)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "lessons", str(lid), old)))
        out = self.S.delete_page(lid, ids[2])
        self.assertEqual([p["ord"] for p in out["pages"]], [1, 2])
        img = self.S.page_image(lid, ids[0])
        self.assertEqual(img.ctype, "image/png")
        self.assertIn(b"NEW", img.data)
        # les images sont dans le dossier de données, jamais dans le projet
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "lessons", str(lid), new["file"])))


class AnalysisTests(LessonBase):
    def test_orientation_note_only_when_problem(self):
        # Réponses réellement observées avec Gemini : une page droite ne doit pas produire d'alerte.
        self.assertEqual(L._orientation_note("L'image est orientée normalement."), "")
        self.assertEqual(L._orientation_note(""), "")
        self.assertTrue(L._orientation_note("L'image est pivotée de 90 degrés vers la gauche."))
        self.assertTrue(L._orientation_note("Page à l'envers (180°)."))

    def test_multi_page_handwriting_blur_rotation(self):
        lid = self.new_lesson([b"HANDWRITTEN ROTATED", b"BLURRY"])
        self.fake.image_counts.clear()
        out = self.S.analyze(lid)
        self.assertEqual(self.fake.image_counts, [2])  # les deux pages, en une requête
        a = out["analysis"]
        self.assertEqual(out["status"], "review")
        self.assertEqual(out["title"], "Le cas possessif (génitif)")
        self.assertTrue(a["unreadable"])  # zone illisible signalée, pas inventée
        self.assertEqual(a["pages"][-1]["legibility"], "partial")
        self.assertIn("contrôle", " ".join(a["teacher_notes"]))
        self.assertTrue(any(n["from_handwriting"] for n in a["notions"]))
        self.assertTrue(a["pages"][0]["orientation_note_fr"])
        self.assertTrue(a["additions"])  # compléments séparés du cours
        self.assertEqual(out["log"][-1]["images_sent"], 2)
        self.assertTrue(all(p["analyzed"] for p in out["pages"]))
        # le prompt impose la fidélité au document et la distinction attendu / présenté
        prompt = "\n".join(p.get("text", "") for p in self.fake.bodies[-1]["contents"][0]["parts"])
        self.assertIn("DO NOT guess", prompt)
        self.assertIn("'explicit' only if the document says so", prompt)

    def test_images_never_resent_after_analysis(self):
        lid = self.new_lesson([b"", b""])
        self.S.analyze(lid)
        self.fake.image_counts.clear()
        a = self.S.get(lid)["analysis"]
        self.S.save_review(lid, {"title": "Génitif", "notions": a["notions"], "expectations": a["expectations"]})
        self.S.set_goal(lid, {"level": "B2", "preset": "use"})
        self.S.generate_plan(lid)
        res = self.answer_step(lid, 0, lambda p: p["answer"])
        self.S.check(lid, self.S.start_step(lid, 1)["items"][0]["id"], "Paul's book is lying on the table")
        self.assertTrue(res["lesson"]["plan"])
        self.assertTrue(self.fake.image_counts)
        self.assertEqual(set(self.fake.image_counts), {0})  # aucune image après l'analyse
        # ajout d'une page : seule la nouvelle part ; réanalyse explicite : seule cette page part
        self.S.add_page(lid, b64(png(marker=b"EXTRA")))
        self.assertEqual(self.S.get(lid)["pending_pages"], 1)
        self.fake.image_counts.clear()
        self.S.analyze(lid)
        self.assertEqual(self.fake.image_counts, [1])
        pid = self.S.get(lid)["pages"][0]["id"]
        self.fake.image_counts.clear()
        out = self.S.analyze(lid, page_id=pid)
        self.assertEqual(self.fake.image_counts, [1])
        self.assertIn("réanalysée", out["analysis"]["summary_fr"])
        self.assertIn("RE-SCANNED", "\n".join(p.get("text", "") for p in self.fake.bodies[-1]["contents"][0]["parts"]))
        with self.assertRaises(ApiError):
            self.S.analyze(lid)  # plus rien de nouveau à analyser

    def test_not_an_english_lesson(self):
        lid = self.new_lesson([b"NOTENGLISH"])
        out = self.S.analyze(lid)
        self.assertFalse(out["analysis"]["is_english_lesson"])

    def test_api_errors_keep_the_lesson(self):
        lid = self.new_lesson([b""])
        for key, code in (("AIzaQUOTA_xxxxxxxxxxxxxxxxxx", "quota"), ("AIzaBAD_xxxxxxxxxxxxxxxxxxxx", "invalid_key")):
            self.c.config.set_api_key(key)
            with self.assertRaises(GeminiError) as cm:
                self.S.analyze(lid)
            self.assertEqual(cm.exception.code, code)
        self.c.config.set_api_key("")
        with self.assertRaises(GeminiError) as cm:
            self.S.analyze(lid)
        self.assertEqual(cm.exception.code, "no_key")
        # absence de connexion Internet
        offline = Coach(self.dir, gemini_base_url="http://127.0.0.1:9", backup=False)
        offline.config.set_api_key(GOOD_KEY)
        offline.ai.timeout = 3
        with self.assertRaises(GeminiError) as cm:
            offline.lessons.analyze(lid)
        self.assertEqual(cm.exception.code, "network")
        offline.db.close()
        out = self.S.get(lid)
        self.assertEqual(out["status"], "draft")  # rien de perdu : on peut réessayer
        self.assertEqual(len(out["pages"]), 1)


class PathTests(LessonBase):
    def test_review_goal_and_plan(self):
        lid = self.new_lesson([b"HANDWRITTEN"])
        a = self.S.analyze(lid)["analysis"]
        with self.assertRaises(ApiError):
            self.S.set_goal(lid, {"level": "B1"})  # cours pas encore vérifié
        notions = [n for n in a["notions"] if not n["from_handwriting"]]
        notions.append({"name": "Double possesseur", "rule_fr": "John and Mary's house", "user_added": True})
        exps = a["expectations"] + [{"text_fr": "Contrôle vendredi : 20 phrases", "skill": "use"}]
        out = self.S.save_review(lid, {"title": "Mon génitif", "notions": notions, "expectations": exps, "additions": []})
        self.assertEqual(out["title"], "Mon génitif")
        self.assertEqual(out["status"], "goal")
        self.assertTrue(out["analysis"]["validated"])
        self.assertEqual(out["analysis"]["additions"], [])
        self.assertEqual(out["analysis"]["expectations"][-1]["basis"], "learner")
        added = out["analysis"]["notions"][-1]
        self.assertTrue(added["id"].startswith("u") and added["user_added"])
        with self.assertRaises(ApiError):
            self.S.save_review(lid, {"notions": []})
        with self.assertRaises(ApiError):
            self.S.set_goal(lid, {"level": "Z9"})
        self.S.set_goal(lid, {"level": "A2", "preset": "exam", "teacher_oral": "Insister sur les pluriels",
                              "test_scope": "Exercices 1 à 3", "minutes": "45"})
        out = self.S.generate_plan(lid)
        steps = out["plan"]["steps"]
        self.assertEqual(out["status"], "learning")
        self.assertEqual(len(steps), 3)
        self.assertTrue(steps[-1]["final"])
        self.assertNotIn("zz", steps[1]["notions"])  # notion inconnue écartée
        prompt = self.fake.bodies[-1]["contents"][0]["parts"][0]["text"]
        # niveau = langue des exercices, jamais assouplissement des règles ; attentes du prof transmises
        self.assertIn("NEVER relaxes the grammar rules", prompt)
        self.assertIn("Insister sur les pluriels", prompt)
        self.assertIn("Exercices 1 à 3", prompt)
        d = self.S.start_step(lid, 0)
        self.assertGreaterEqual(len(d["items"]), 3)
        self.assertTrue(d["notions"] and d["step"]["intro_fr"])
        self.assertNotIn("answer", d["items"][0])  # la réponse n'est jamais envoyée avant la correction
        with self.assertRaises(ApiError):
            self.S.start_step(lid, 2)  # étapes dans l'ordre

    def test_grading_accepts_correct_alternatives(self):
        lid = self.ready_lesson()
        d = self.S.start_step(lid, 0)
        by_fmt = {}
        for it in d["items"]:
            by_fmt.setdefault(it["format"], it)
        gap = by_fmt["gap"]
        r = self.S.check(lid, gap["id"], self.c.db.get_item(gap["id"])["payload"]["answer"])
        self.assertTrue(r["correct"])
        self.assertEqual(r["method"], "local")
        mcq = by_fmt["mcq"]
        r = self.S.check(lid, mcq["id"], "my fathers")
        self.assertFalse(r["correct"])
        self.assertEqual(r["error_type"], "wrong_choice")
        self.assertTrue(r["explanation_fr"] and r["extra_example"] and r["rework_fr"])
        # traduction : formulation différente mais correcte -> acceptée par l'IA
        self.S.finish_step(lid, 0)
        d1 = self.S.start_step(lid, 1)
        tr = next(it for it in d1["items"] if it["format"] == "translate_fr_en")
        r = self.S.check(lid, tr["id"], "Paul's book is lying on the table")
        self.assertTrue(r["correct"])
        self.assertEqual(r["method"], "ai")
        self.assertEqual(r["score"], 1.0)
        prompt = self.fake.bodies[-1]["contents"][0]["parts"][0]["text"]
        self.assertIn("NEVER mark an answer wrong only because it differs", prompt)
        self.assertIn("Rule of the learner's lesson", prompt)
        r = self.S.check(lid, tr["id"], "Paul book is on the table, wrong")
        self.assertFalse(r["correct"])
        self.assertEqual(r["error_type"], "grammar")
        self.assertTrue(r["feedback_fr"] and r["corrected_answer"] and r["rework_fr"])
        r = self.S.check(lid, tr["id"], "Paul's book naturally is on the table")
        self.assertTrue(r["correct"])
        self.assertEqual(r["error_type"], "unnatural")
        self.assertLess(r["score"], 1.0)
        r = self.S.check(lid, tr["id"], "Paul's book, unsure")
        self.assertTrue(r["uncertain"])  # doute signalé
        r = self.S.check(lid, tr["id"], "")
        self.assertEqual(r["error_type"], "empty")
        # sans IA : jamais déclaré faux à tort, signalé « à vérifier »
        self.c.config.set_api_key("")
        r = self.S.check(lid, tr["id"], "The book belonging to Paul is on the table")
        self.assertEqual(r["method"], "uncertain")
        self.assertTrue(r["uncertain"])
        self.c.override_attempt(r["attempt_id"])
        self.assertEqual(self.c.db.one("SELECT score FROM attempts WHERE id=?", (r["attempt_id"],))["score"], 1)

    def test_adaptation_remediation_and_difficulty(self):
        lid = self.ready_lesson()
        # étape 1 : erreurs répétées sur n1 -> remédiation insérée juste après
        res = self.answer_step(lid, 0, lambda p: "wrong" if p["notion_id"] == "n1" else p["answer"])
        steps = res["lesson"]["plan"]["steps"]
        self.assertTrue(steps[1]["remedial"])
        self.assertEqual(steps[1]["notions"], ["n1"])
        self.assertTrue(any("remédiation" in m for m in res["messages"]))
        d = self.S.start_step(lid, 1)
        self.assertIn("remédiation", d["step"]["intro_fr"])
        self.assertIn("REMEDIATION", self.fake.bodies[-1]["contents"][0]["parts"][0]["text"])
        # au plus 2 remédiations par notion
        for _ in range(3):
            cur = self.S.get(lid)["current_step"]
            st = self.S.get(lid)["plan"]["steps"][cur]
            if st["final"]:
                break
            self.answer_step(lid, cur, lambda p: "wrong" if p["notion_id"] == "n1" else p["answer"])
        rem = [s for s in self.S.get(lid)["plan"]["steps"] if s["remedial"] and "n1" in s["notions"]]
        self.assertLessEqual(len(rem), 2)
        # autre leçon : tout juste -> difficulté des étapes suivantes augmentée
        lid2 = self.ready_lesson()
        before = self.S.get(lid2)["plan"]["steps"][1]["difficulty"]
        res = self.answer_step(lid2, 0, lambda p: p["answer"])
        self.assertEqual(res["lesson"]["plan"]["steps"][1]["difficulty"], before + 1)
        self.assertTrue(res["messages"])

    def test_final_evaluation_is_demanding_and_transparent(self):
        lid = self.ready_lesson(level="B1")
        for i in range(2):
            self.answer_step(lid, i, lambda p: p["answer"])
        final_idx = len(self.S.get(lid)["plan"]["steps"]) - 1
        d = self.S.start_step(lid, final_idx)
        self.assertEqual(len(d["items"]), 12)
        self.assertTrue(all(it["topic_title"] == "Évaluation finale" for it in d["items"]))  # pas d'indice
        self.assertIn("FINAL EVALUATION", self.fake.bodies[-1]["contents"][0]["parts"][0]["text"])
        # 83 % de bonnes réponses, mais échec sur la production et les exercices difficiles -> PAS validé
        for it in d["items"]:
            p = self.c.db.get_item(it["id"])["payload"]
            self.S.check(lid, it["id"], "wrong" if p["format"] == "situation" else p["answer"])
        res = self.S.finish_step(lid, final_idx)["result"]
        self.assertGreaterEqual(res["raw"], 0.8)
        self.assertFalse(res["achieved"])
        crit = {c["id"]: c for c in res["criteria"]}
        self.assertFalse(crit["production"]["ok"])
        self.assertFalse(crit["hard"]["ok"])
        self.assertEqual(res["verdict"], "Proche de l'objectif")
        self.assertEqual(res["estimated"], "A2")
        self.assertEqual(res["target"], "B1")
        self.assertTrue(res["method_fr"])
        self.assertTrue(res["recurring"])  # erreurs récurrentes repérées
        self.assertEqual(self.S.get(lid)["status"], "revise")
        # parcours de révision ciblé, puis nouvelle évaluation (2e tentative)
        out = self.S.revision(lid)
        steps = out["plan"]["steps"]
        self.assertTrue(steps[-1]["final"] and steps[-1]["round"] == 2)
        self.assertTrue(any(s["remedial"] for s in steps[final_idx + 1:]))
        self.assertEqual(out["status"], "learning")
        for i in range(final_idx + 1, len(steps) - 1):
            self.answer_step(lid, i, lambda p: p["answer"])
        res = self.answer_step(lid, len(steps) - 1, lambda p: p["answer"])["result"]
        self.assertTrue(res["achieved"])
        self.assertEqual(res["estimated"], "B1")
        self.assertEqual(len(res["history"]), 2)
        self.assertEqual(self.S.get(lid)["status"], "done")

    def test_uncovered_notion_blocks_validation(self):
        # une notion du cours non évaluée par le test final -> objectif non validé (transparence)
        lid = self.ready_lesson([b"HANDWRITTEN"])
        for i in range(2):
            self.answer_step(lid, i, lambda p: p["answer"])
        n = len(self.S.get(lid)["plan"]["steps"])
        res = self.answer_step(lid, n - 1, lambda p: p["answer"])["result"]
        crit = {c["id"]: c for c in res["criteria"]}
        self.assertFalse(crit["coverage"]["ok"])
        self.assertIn("children", crit["coverage"]["detail"])
        self.assertFalse(res["achieved"])

    def test_resume_restart_and_delete(self):
        lid = self.ready_lesson()
        self.answer_step(lid, 0, lambda p: p["answer"])
        items_step1 = self.S.start_step(lid, 1)["items"]
        # reprise après redémarrage de l'application
        c2 = Coach(self.dir, gemini_base_url=self.url, backup=False)
        g = c2.lessons.get(lid)
        self.assertEqual(g["current_step"], 1)
        self.assertEqual(g["plan"]["steps"][0]["status"], "done")
        self.assertEqual([i["id"] for i in c2.lessons.start_step(lid, 1)["items"]], [i["id"] for i in items_step1])
        c2.db.close()
        lst = self.S.list()["lessons"]
        self.assertEqual(lst[0]["steps_done"], 1)
        self.assertEqual(lst[0]["level"], "B1")
        # recommencer : progression remise à zéro, cours et objectif conservés
        out = self.S.restart(lid)
        self.assertTrue(all(s["status"] == "todo" and not s["n_items"] for s in out["plan"]["steps"]))
        self.assertTrue(out["analysis"]["validated"] and out["goal"])
        # suppression : leçon, pages, images, exercices et réponses ; l'autre leçon est intacte
        other = self.ready_lesson()
        self.S.delete(lid)
        with self.assertRaises(ApiError):
            self.S.get(lid)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "lessons", str(lid))))
        self.assertEqual(self.c.db.scalar("SELECT COUNT(*) FROM attempts WHERE topic LIKE ?", (f"lesson:{lid}:%",)), 0)
        self.assertEqual(self.c.db.scalar("SELECT COUNT(*) FROM items WHERE topic LIKE ?", (f"lesson:{lid}:%",)), 0)
        self.assertEqual(self.c.db.scalar("SELECT COUNT(*) FROM lesson_pages WHERE lesson_id=?", (lid,)), 0)
        self.assertTrue(self.S.get(other)["pages"])

    def test_export_reset_keep_images_safe(self):
        lid = self.ready_lesson()
        exp = json.dumps(self.c.export())
        self.assertIn("lesson_pages", exp)
        self.assertNotIn(base64.b64encode(png())[:40].decode(), exp)  # pas d'images dans l'export
        self.c.reset()
        self.assertEqual(self.c.db.scalar("SELECT COUNT(*) FROM lessons"), 0)
        moved = [d for d in os.listdir(os.path.join(self.dir, "backups")) if d.startswith("lessons-avant")]
        self.assertEqual(len(moved), 1)  # images déplacées dans les sauvegardes, pas supprimées
        self.assertTrue(os.path.isdir(os.path.join(self.dir, "backups", moved[0], str(lid))))


class MigrationTests(unittest.TestCase):
    def test_v1_database_is_upgraded_without_loss(self):
        d = tempfile.mkdtemp()
        try:
            path = os.path.join(d, "data.db")
            con = sqlite3.connect(path)
            con.executescript(dbmod.SCHEMA)  # base v1 (sans les tables des leçons)
            con.execute("INSERT INTO meta(key, value) VALUES('schema_version', '1')")
            con.execute("INSERT INTO settings(key, value) VALUES('name', '\"Alex\"')")
            con.execute("INSERT INTO cards(word, translation, due) VALUES('apple', 'pomme', '2026-01-01T00:00:00Z')")
            con.execute("INSERT INTO attempts(item_id, kind, topic, correct, score, day) VALUES('g:passive:0', 'grammar', "
                        "'passive', 1, 1, '2026-12-01')")
            con.commit()
            con.close()
            c = Coach(d, backup=False)
            self.assertEqual(c.db.scalar("SELECT value FROM meta WHERE key='schema_version'"), "2")
            self.assertEqual(c.settings()["name"], "Alex")
            self.assertEqual(c.db.scalar("SELECT COUNT(*) FROM cards"), 1)
            self.assertEqual(c.db.scalar("SELECT COUNT(*) FROM attempts"), 1)
            self.assertEqual(c.lessons.list()["lessons"], [])
            c.db.close()
            c = Coach(d, backup=False)  # réouverture : idempotent
            self.assertEqual(c.db.scalar("SELECT COUNT(*) FROM cards"), 1)
            c.db.close()
        finally:
            shutil.rmtree(d, ignore_errors=True)


class LessonHttpTests(LessonBase):
    def setUp(self):
        super().setUp()
        self.srv = make_server(self.c, 0)
        import threading
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.port

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def req(self, method, path, body=None, headers=None):
        h = {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json"}
        if method != "GET":
            h.update({"X-Requested-With": "EnglishCoach", "Origin": f"http://127.0.0.1:{self.port}"})
        h.update(headers or {})
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, json.dumps(body) if body is not None else None, h)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, data, r.getheader("Content-Type")

    def test_upload_and_image_route(self):
        st, data, _ = self.req("POST", "/api/lessons", {"title": "HTTP"})
        lid = json.loads(data)["id"]
        st, data, _ = self.req("POST", f"/api/lessons/{lid}/pages", b64(png(marker=b"HTTPIMG")))
        self.assertEqual(st, 200)
        pid = json.loads(data)["pages"][0]["id"]
        st, data, ctype = self.req("GET", f"/api/lessons/{lid}/pages/{pid}/image", headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual((st, ctype), (200, "image/png"))
        self.assertIn(b"HTTPIMG", data)
        st, _, _ = self.req("GET", f"/api/lessons/{lid}/pages/{pid}/image", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st, 403)  # une page web tierce ne peut pas afficher vos cours
        st, _, _ = self.req("POST", f"/api/lessons/{lid}/pages", b64(png()), headers={"X-Requested-With": "x"})
        self.assertEqual(st, 403)
        st, data, _ = self.req("POST", f"/api/lessons/{lid}/pages", b64(b"not an image at all" * 40))
        self.assertEqual(st, 415)
        st, data, _ = self.req("POST", f"/api/lessons/{lid}/analyze", {})
        self.assertEqual(st, 200)
        st, _, _ = self.req("DELETE", f"/api/lessons/{lid}", {})
        self.assertEqual(st, 200)


if __name__ == "__main__":
    unittest.main()
