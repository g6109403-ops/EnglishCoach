"""Tests du backend : évaluation, répétition espacée, configuration sécurisée, client Gemini
(erreurs comprises), logique métier complète et serveur HTTP.

Lancer :  python -m unittest discover -s tests -v   (depuis le dossier du projet)
Aucun appel réseau réel : un faux serveur Gemini local est utilisé.
"""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import evaluate, srs  # noqa: E402
from app.config import Config  # noqa: E402
from app.core import ApiError, Coach  # noqa: E402
from app.gemini import GeminiClient, GeminiError  # noqa: E402
from app.server import make_server  # noqa: E402
import fake_gemini  # noqa: E402

GOOD_KEY = "AIzaGOOD_test_key_0123456789"


class EvaluateTests(unittest.TestCase):
    def test_contractions_and_case(self):
        self.assertTrue(evaluate.matches("I've lived here", ["I have lived here."]))
        self.assertTrue(evaluate.matches("she doesn't EAT meat", ["She does not eat meat"]))
        self.assertTrue(evaluate.matches("I won't go", ["I will not go"]))
        self.assertTrue(evaluate.matches("I'd finished", ["I had finished"]))
        self.assertTrue(evaluate.matches("It’s cold", ["It is cold"]))  # apostrophe typographique
        self.assertFalse(evaluate.matches("I have live here", ["I have lived here"]))

    def test_check_local_formats(self):
        mcq = {"format": "mcq", "answer": "is spoken", "options": ["speaks", "is spoken"]}
        self.assertTrue(evaluate.check_local(mcq, "is spoken"))
        self.assertFalse(evaluate.check_local(mcq, "speaks"))
        gap = {"format": "gap", "prompt": "My sister ____ (work) in a hospital.", "answer": "works", "accepted_answers": []}
        self.assertTrue(evaluate.check_local(gap, "works"))
        self.assertTrue(evaluate.check_local(gap, "My sister works in a hospital."))  # phrase entière recopiée
        self.assertFalse(evaluate.check_local(gap, "work"))
        self.assertFalse(evaluate.check_local(gap, ""))
        open_item = {"format": "rephrase", "answer": "Hamlet was written by Shakespeare.", "accepted_answers": []}
        self.assertTrue(evaluate.check_local(open_item, "hamlet was written by shakespeare"))
        self.assertIsNone(evaluate.check_local(open_item, "Hamlet had been written by Shakespeare"))  # à juger par l'IA
        fr = {"format": "translate_en_fr", "answer": "J'ai terminé.", "accepted_answers": []}
        self.assertTrue(evaluate.check_local(fr, "j'ai termine"))

    def test_word_diff(self):
        score, marks = evaluate.word_diff("I was cooking dinner.", "i was cooking diner")
        self.assertAlmostEqual(score, 0.75)
        self.assertEqual([m[1] for m in marks], [True, True, True, False])
        self.assertEqual(evaluate.word_diff("Hello world", "hello world")[0], 1.0)


class SrsTests(unittest.TestCase):
    def test_progression(self):
        c = {"ef": 2.5, "interval": 0, "reps": 0, "lapses": 0}
        r1 = srs.schedule(c, 2)
        self.assertEqual(r1["interval"], 1)
        r2 = srs.schedule(r1, 2)
        self.assertEqual(r2["interval"], 4)
        r3 = srs.schedule(r2, 2)
        self.assertEqual(r3["interval"], 10)
        easy = srs.schedule(r2, 3)
        self.assertGreater(easy["interval"], r3["interval"])  # les mots faciles reviennent moins souvent
        fail = srs.schedule(r3, 0)
        self.assertEqual(fail["reps"], 0)
        self.assertEqual(fail["lapses"], 1)
        self.assertLess(fail["ef"], r3["ef"])  # les mots difficiles reviennent plus souvent
        self.assertLess(srs.parse_iso(fail["due"]), srs.parse_iso(r1["due"]))


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_key_is_encrypted_on_disk(self):
        cfg = Config(self.dir)
        cfg.set_api_key(GOOD_KEY)
        raw = open(os.path.join(self.dir, "config.json"), encoding="utf-8").read()
        self.assertNotIn(GOOD_KEY, raw)
        self.assertEqual(Config(self.dir).api_key(), GOOD_KEY)
        self.assertNotIn(GOOD_KEY, cfg.masked_key())

    def test_plaintext_key_migrated(self):
        with open(os.path.join(self.dir, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"gemini_api_key": GOOD_KEY}, f)
        cfg = Config(self.dir)
        self.assertEqual(cfg.api_key(), GOOD_KEY)
        raw = open(os.path.join(self.dir, "config.json"), encoding="utf-8").read()
        self.assertNotIn(GOOD_KEY, raw)


class GeminiClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = fake_gemini.start()
        cls.url = f"http://127.0.0.1:{cls.fake.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()

    def client(self, key, model="gemini-flash-latest", timeout=10):
        return GeminiClient(lambda: key, lambda: model, base_url=self.url, timeout=timeout)

    def code_of(self, fn):
        with self.assertRaises(GeminiError) as cm:
            fn()
        return cm.exception

    def test_ok_and_key_in_header_only(self):
        c = self.client(GOOD_KEY)
        self.assertEqual(c.generate("sys", "Say OK."), "OK")
        self.assertTrue(all(not r["key_in_url"] for r in self.fake.requests))
        models = c.list_models()
        self.assertIn("gemini-flash-latest", [m["name"] for m in models])
        self.assertNotIn("text-embedding-004", [m["name"] for m in models])

    def test_errors(self):
        self.assertEqual(self.code_of(lambda: self.client("").generate("s", "x")).code, "no_key")
        self.assertEqual(self.code_of(lambda: self.client("AIzaBAD_xxxxxxxxxxxxxxxx").generate("s", "x")).code, "invalid_key")
        e = self.code_of(lambda: self.client("AIzaQUOTA_xxxxxxxxxxxxxxx").generate("s", "x"))
        self.assertEqual(e.code, "quota")
        self.assertEqual(e.retry_after, 7.0)
        self.assertEqual(self.code_of(lambda: self.client("AIzaDOWN_xxxxxxxxxxxxxxxx").generate("s", "x")).code, "overloaded")
        self.assertEqual(self.code_of(lambda: self.client("AIzaSLOW_xxxxxxxxxxxxxxxx", timeout=1).generate("s", "x")).code, "timeout")
        self.assertEqual(self.code_of(lambda: self.client(GOOD_KEY, model="gemini-unknown").generate("s", "x")).code, "model_not_found")
        dead = GeminiClient(lambda: GOOD_KEY, lambda: "gemini-flash-latest", base_url="http://127.0.0.1:9", timeout=3)
        self.assertEqual(self.code_of(lambda: dead.generate("s", "x")).code, "network")
        # le message d'erreur ne contient jamais la clé
        e = self.code_of(lambda: self.client("AIzaBAD_secret_value_1234").generate("s", "x"))
        self.assertNotIn("AIzaBAD_secret_value_1234", str(e) + e.message + e.detail)

    def test_overloaded_model_falls_back(self):
        c = self.client("AIzaBUSY_xxxxxxxxxxxxxxxxxxx")
        self.fake.models_called.clear()
        self.assertEqual(c.generate("s", "Say OK."), "OK")
        self.assertEqual(c.last_model, "gemini-3-flash-preview")
        self.assertEqual(self.fake.models_called, ["gemini-flash-latest", "gemini-flash-latest", "gemini-3-flash-preview"])
        # le modèle saturé est ensuite évité quelque temps : pas de nouvelle attente
        self.fake.models_called.clear()
        c.generate("s", "Say OK.")
        self.assertEqual(self.fake.models_called, ["gemini-3-flash-preview"])
        # un modèle de secours inexistant (404) est ignoré sans compter comme un essai
        c2 = self.client("AIzaGONE_xxxxxxxxxxxxxxxxxxx")
        self.assertEqual(c2.generate("s", "Say OK."), "OK")
        self.assertEqual(c2.last_model, "gemini-flash-lite-latest")
        self.assertIn("gemini-3-flash-preview", c2._dead)
        # si tout est saturé : erreur claire « overloaded »
        self.assertEqual(self.code_of(lambda: self.client("AIzaDOWN_xxxxxxxxxxxxxxxx").generate("s", "x")).code, "overloaded")

    def test_key_never_sent_elsewhere(self):
        # adresse autre que l'API officielle de Google ou un serveur local de test : refusée
        for bad in ("https://evil.example.com/v1beta", "http://192.168.1.5:8080",
                    "https://generativelanguage.googleapis.com.evil.com/v1beta", "file:///C:/x", ""):
            with self.assertRaises(ValueError, msg=bad):
                GeminiClient(lambda: GOOD_KEY, lambda: "m", base_url=bad)
        GeminiClient(lambda: GOOD_KEY, lambda: "m")  # adresse officielle par défaut : acceptée
        # une redirection HTTP n'est jamais suivie (l'en-tête avec la clé ne part pas ailleurs)
        import http.server
        received = []

        class Catcher(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(dict(self.headers))
                self.send_response(200)
                self.end_headers()
            do_GET = do_POST

            def log_message(self, *a):
                pass

        catcher = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Catcher)
        target = f"http://127.0.0.1:{catcher.server_address[1]}/stolen"

        class Redirector(Catcher):
            def do_POST(self):
                self.send_response(307)
                self.send_header("Location", target)
                self.send_header("Content-Length", "0")
                self.end_headers()
            do_GET = do_POST

        redirector = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirector)
        for s in (catcher, redirector):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            c = GeminiClient(lambda: GOOD_KEY, lambda: "gemini-flash-latest",
                             base_url=f"http://127.0.0.1:{redirector.server_address[1]}", timeout=5)
            self.assertRaises(GeminiError, lambda: c.generate("s", "x"))
            self.assertEqual(received, [])
        finally:
            for s in (catcher, redirector):
                s.shutdown()
                s.server_close()

    def test_thinking_fallback(self):
        # modèle 2.5 : thinkingBudget accepté ; si thinkingLevel refusé, nouvel essai sans
        c = self.client(GOOD_KEY, model="gemini-2.5-flash")
        self.assertEqual(c.generate("s", "Say OK."), "OK")
        self.assertEqual(self.fake.bodies[-1]["generationConfig"]["thinkingConfig"], {"thinkingBudget": 0})


class CoachTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake = fake_gemini.start()
        cls.url = f"http://127.0.0.1:{cls.fake.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.c = Coach(self.dir, gemini_base_url=self.url, backup=False)

    def tearDown(self):
        self.c.db.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def with_key(self, key=GOOD_KEY):
        r = self.c.set_api_key(key)
        return r

    def test_no_key_features_degrade_gracefully(self):
        with self.assertRaises(GeminiError) as cm:
            self.c.chat_create("natural", "kind", "Travel")
        self.assertEqual(cm.exception.code, "no_key")
        # fonctionnalités hors IA disponibles
        self.assertTrue(self.c.builtin_exercises("passive", 5)["items"])
        res = self.c.check_answer("g:passive:2", "Hamlet had been composed by Shakespeare")
        self.assertEqual(res["method"], "uncertain")  # pas d'IA : à confirmer par l'utilisateur
        self.c.override_attempt(res["attempt_id"])
        self.assertEqual(self.c.db.scalar("SELECT correct FROM attempts WHERE id=?", (res["attempt_id"],)), 1)
        self.assertTrue(self.c.reading_list()["texts"])
        self.assertTrue(self.c.dictation_set("B1")["sentences"])

    def test_key_validation(self):
        r = self.with_key()
        self.assertTrue(r["ok"])
        self.assertTrue(self.c.ai_status()["configured"])
        bad = self.c.set_api_key("AIzaBAD_xxxxxxxxxxxxxxxxxxxx")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error"]["code"], "invalid_key")
        with self.assertRaises(ApiError):
            self.c.set_api_key("not a key")

    def test_chat_flow_with_context_and_corrections(self):
        self.with_key()
        s = self.c.chat_create("teacher", "strict", "Travel and holidays", "B1")
        sid = s["session"]["id"]
        self.assertEqual(len(s["messages"]), 1)
        r = self.c.chat_send(sid, "Last summer I goed to Paris with my family.")
        corr = r["user_message"]["meta"]["corrections"]
        self.assertEqual(corr[0]["corrected"], "went")
        self.assertIn("Paris", r["reply"]["content"])
        # le contexte est conservé au fil des messages
        r2 = self.c.chat_send(sid, "It was beautiful and the food was great.")
        self.assertIn("Paris", r2["reply"]["content"])
        body = self.fake.bodies[-1]
        self.assertIn("Travel and holidays", body["systemInstruction"]["parts"][0]["text"])
        self.assertIn("TEACHER MODE", body["systemInstruction"]["parts"][0]["text"])
        self.assertGreaterEqual(len(body["contents"]), 4)
        # bilan
        recap = self.c.chat_recap(sid)["recap"]
        self.assertEqual(recap["stats"]["messages"], 2)
        self.assertEqual(recap["stats"]["errors"], 1)
        self.assertTrue(self.c.chat_hint(sid)["suggestions"])
        self.assertTrue(self.c.translate("That's interesting!")["translation"])
        self.assertTrue(self.c.mistakes()["conversation"])
        # mode naturel
        self.c.chat_update(sid, {"mode": "natural"})
        self.c.chat_send(sid, "Hello again")
        self.assertIn("NATURAL CONVERSATION MODE", self.fake.bodies[-1]["systemInstruction"]["parts"][0]["text"])

    def test_chat_error_then_retry(self):
        self.with_key()
        sid = self.c.chat_create("natural", "kind", "Food")["session"]["id"]
        self.c.config.set_api_key("AIzaDOWN_xxxxxxxxxxxxxxxxxx")
        with self.assertRaises(GeminiError):
            self.c.chat_send(sid, "I like pizza.")
        msgs = self.c.chat_get(sid)["messages"]
        self.assertEqual(msgs[-1]["role"], "user")  # le message n'est pas perdu
        self.c.config.set_api_key(GOOD_KEY)
        r = self.c.chat_retry(sid)
        self.assertEqual(r["user_message"]["content"], "I like pizza.")
        self.assertEqual(len(self.c.chat_get(sid)["messages"]), 3)

    def test_long_conversation_summary(self):
        self.with_key()
        sid = self.c.chat_create("natural", "native", "Free conversation")["session"]["id"]
        for i in range(22):
            self.c.chat_send(sid, f"Message number {i} about my trip to Paris.")
        s = self.c.db.one("SELECT summary, summarized_upto FROM chat_sessions WHERE id=?", (sid,))
        self.assertTrue(s["summary"])
        self.assertGreater(s["summarized_upto"], 0)
        last = self.fake.bodies[-1]
        self.assertIn("Summary of the earlier part", last["systemInstruction"]["parts"][0]["text"])
        self.assertLessEqual(len(last["contents"]), 26)

    def test_ai_exercises_and_open_answer_grading(self):
        self.with_key()
        items = self.c.generate_exercises("present_perfect", ["translate_fr_en", "mcq"], 4, "B1")["items"]
        self.assertEqual(len(items), 4)
        self.assertNotIn("answer", items[0])  # la réponse n'est pas envoyée au navigateur
        tr = next(i for i in items if i["format"] == "translate_fr_en")
        exact = self.c.check_answer(tr["id"], "I've finished")
        self.assertTrue(exact["correct"])
        self.assertEqual(exact["method"], "local")
        other = self.c.check_answer(tr["id"], "I am done now")  # formulation différente -> jugée par l'IA
        self.assertEqual(other["method"], "ai")
        self.assertTrue(other["correct"])
        wrong = self.c.check_answer(tr["id"], "wrong answer here")
        self.assertFalse(wrong["correct"])
        mcq = next(i for i in items if i["format"] == "mcq")
        self.assertIn("have lived", mcq["options"])
        # erreur d'IA pendant la correction : réponse « à vérifier », pas de plantage
        self.c.config.set_api_key("AIzaQUOTA_xxxxxxxxxxxxxxxxx")
        r = self.c.check_answer(tr["id"], "I have now finished it")
        self.assertEqual(r["method"], "uncertain")
        self.assertEqual(r["ai_error"]["code"], "quota")

    def test_reading_dialogue_vocab_ai(self):
        self.with_key()
        t = self.c.reading_generate("B1", "science", "space")
        self.assertTrue(t["questions"])
        res = self.c.reading_submit(t["id"], {"0": "In bags", "1": "True", "2": "to stay up in the air"})
        self.assertEqual(res["score"], 1.0)
        self.assertIn(t["id"], [x["id"] for x in self.c.reading_list()["texts"]])
        d = self.c.dialogue_generate("A2", "bakery")
        self.assertTrue(d["lines"])
        dr = self.c.reading_submit(d["id"], {"0": "Two croissants"}, kind="dialogue")
        self.assertEqual(dr["score"], 1.0)
        words = self.c.ai_words("travel", 5)["words"]
        self.assertTrue(words)
        self.c.add_card(dict(words[0], source="ai"))
        self.assertEqual(self.c.enrich_word("serendipity")["word"]["word"], "serendipity")
        self.assertTrue(self.c.ai_sentences("B1", "pronunciation")["sentences"])

    def test_builtin_reading_open_question_without_ai(self):
        r = self.c.reading_submit("r_b1_sleep", {"0": "Mainly for biological reasons", "3": "Students were more awake"})
        q3 = r["results"][3]
        self.assertEqual(q3["method"], "uncertain")
        self.assertFalse(r["results"][1]["correct"])  # sans réponse

    def test_placement_adaptive(self):
        right = lambda items: [{"id": i["id"], "answer": self.c.placement[i["id"]]["answer"]} for i in items]
        wrong = lambda items: [{"id": i["id"], "answer": ""} for i in items]
        ans = []
        r = self.c.placement_step("A2", ans)
        self.assertEqual(r["level"], "A2")
        ans += right(r["items"])
        r = self.c.placement_step("A2", ans)
        self.assertEqual(r["level"], "B1")
        ans += right(r["items"])
        r = self.c.placement_step("A2", ans)
        self.assertEqual(r["level"], "B2")
        ans += wrong(r["items"])
        r = self.c.placement_step("A2", ans)
        self.assertTrue(r["done"])
        self.assertEqual(r["result"]["level"], "B1")
        self.assertEqual(self.c.settings()["level"], "B1")
        self.assertTrue(self.c.settings()["onboarded"])
        # débutant : échec dès A1
        r = self.c.placement_step("A1", [])
        r = self.c.placement_step("A1", wrong(r["items"]))
        self.assertEqual(r["result"]["level"], "A1")

    def test_vocab_srs_and_stats_are_real(self):
        stats0 = self.c.stats()["totals"]
        self.assertEqual(stats0["exercises"], 0)
        self.assertEqual(stats0["words_learned"], 0)
        self.c.add_card({"bank_id": "v:travel:0"})
        self.assertTrue(self.c.add_card({"bank_id": "v:travel:0"})["existing"])
        cid = self.c.due_cards()["cards"][0]["id"]
        self.c.review_card(cid, 3)
        self.c.db.ex("UPDATE cards SET due=? WHERE id=?", ("2000-01-01T00:00:00Z", cid))
        self.c.review_card(cid, 3)
        self.assertEqual(self.c.stats()["totals"]["words_learned"], 1)
        self.c.check_answer("g:present_simple:0", "works")
        self.c.check_answer("g:present_simple:1", "Does")
        t = self.c.stats()["totals"]
        self.assertEqual(t["exercises"], 2)
        self.assertEqual(t["accuracy"], 0.5)
        self.c.heartbeat(45)
        self.assertEqual(self.c.today_summary()["seconds"], 45)
        self.assertEqual(self.c.streak()["current"], 1)
        with self.assertRaises(ApiError):
            self.c.review_card(cid, 7)

    def test_weak_points_drive_plan(self):
        for item, wrong in (("g:passive:0", "builded"), ("g:passive:1", "speaks"), ("g:passive:4", "was"),
                            ("g:passive:0", "is built")):
            self.c.check_answer(item, wrong)
        weak = self.c.weak_points()
        self.assertEqual(weak[0]["id"], "passive")
        plan = self.c.daily_plan()
        g = next(t for t in plan["tasks"] if t["id"] == "grammar")
        self.assertIn("Passive", g["title"])
        self.assertIn("faible", g["detail"])
        self.assertTrue(any(t["id"] == "mistakes" for t in plan["tasks"]))
        # corriger l'erreur la retire du carnet
        self.c.check_answer("g:passive:0", "was built")
        self.assertFalse([m for m in self.c.mistakes()["exercises"] if m["item_id"] == "g:passive:0"])

    def test_persistence_export_import_reset(self):
        self.c.update_settings({"name": "Test", "level": "B2"})
        self.c.add_card({"word": "serendipity", "translation": "heureux hasard"})
        self.c.check_answer("g:modals:0", "mustn't")
        self.c.db.close()
        c2 = Coach(self.dir, gemini_base_url=self.url, backup=False)  # « redémarrage »
        self.assertEqual(c2.settings()["name"], "Test")
        self.assertEqual(c2.stats()["totals"]["cards"], 1)
        exp = json.loads(json.dumps(c2.export()))
        c2.reset()
        self.assertEqual(c2.stats()["totals"]["cards"], 0)
        self.assertIsNone(c2.settings()["level"])
        c2.import_data(exp)
        self.assertEqual(c2.stats()["totals"]["cards"], 1)
        self.assertEqual(c2.settings()["level"], "B2")
        with self.assertRaises(ApiError):
            c2.import_data({"foo": 1})
        self.c = c2


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.coach = Coach(cls.dir, backup=False)
        cls.srv = make_server(cls.coach, 0)
        cls.port = cls.srv.port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.coach.db.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def req(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        if body is not None:
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        try:
            return r.status, json.loads(data), r
        except ValueError:
            return r.status, data, r

    W = {"X-Requested-With": "EnglishCoach"}

    def test_health_and_static(self):
        self.assertEqual(self.req("GET", "/api/health")[1]["app"], "EnglishLearning")
        st, data, r = self.req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn(b"English Coach", data)
        self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy"))
        self.assertEqual(self.req("GET", "/js/app.js")[0], 200)
        self.assertEqual(self.req("GET", "/../app/config.py")[0], 404)
        self.assertEqual(self.req("GET", "/%2e%2e/app/config.py")[0], 404)

    def test_security_checks(self):
        self.assertEqual(self.req("POST", "/api/settings", {"name": "x"})[0], 403)  # sans en-tête anti-CSRF
        self.assertEqual(self.req("POST", "/api/settings", {"name": "x"}, {**self.W, "Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.req("GET", "/api/state", host="evil.example:80")[0], 403)  # DNS rebinding
        self.assertEqual(self.req("POST", "/api/settings", {"name": "ok"}, self.W)[0], 200)

    def test_errors_are_clean(self):
        st, data, _ = self.req("POST", "/api/chat", {"mode": "natural"}, self.W)
        self.assertEqual(st, 503)
        self.assertEqual(data["error"]["code"], "no_key")
        self.assertEqual(data["error"]["type"], "ai")
        self.assertEqual(self.req("GET", "/api/grammar/topic/nope")[0], 404)
        self.assertEqual(self.req("GET", "/api/unknown")[0], 404)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", "/api/settings", body=b"{not json", headers={**self.W, "Host": f"127.0.0.1:{self.port}"})
        self.assertEqual(conn.getresponse().status, 400)
        conn.close()
        st, data, _ = self.req("POST", "/api/vocab/cards/999/review", {"grade": 2}, self.W)
        self.assertEqual(st, 404)

    def test_state_never_exposes_key(self):
        self.coach.config.set_api_key(GOOD_KEY)
        try:
            st, data, r = self.req("GET", "/api/state")
            self.assertNotIn(GOOD_KEY, json.dumps(data))
            st, data, r = self.req("GET", "/api/data/export")
            self.assertNotIn(GOOD_KEY, json.dumps(data))
        finally:
            self.coach.config.set_api_key("")


if __name__ == "__main__":
    unittest.main(verbosity=2)
