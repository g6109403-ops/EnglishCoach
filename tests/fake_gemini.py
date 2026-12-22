"""Faux serveur Gemini pour les tests (aucun appel réseau réel).

Il imite l'API REST v1beta : liste des modèles et generateContent, en produisant un JSON
conforme au schéma demandé. La clé envoyée choisit le comportement :
  AIzaBAD…   -> 400 API key not valid
  AIzaQUOTA… -> 429 RESOURCE_EXHAUSTED (retryDelay 7s)
  AIzaDOWN…  -> 503 UNAVAILABLE
  AIzaSLOW…  -> réponse après 3 s
  AIzaBUSY…  -> gemini-flash-latest saturé (503), autres modèles OK
  AIzaGONE…  -> comme BUSY, et gemini-3-flash-preview inexistant (404)
  autre      -> réponse valide
"""
import base64
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FORMATS_SAMPLE = {
    "gap": {"instruction": "Complétez.", "prompt": "She ____ (go) to school every day.", "answer": "goes", "accepted_answers": [], "options": []},
    "mcq": {"instruction": "Choisissez.", "prompt": "I ____ here since 2019.", "answer": "have lived", "accepted_answers": [],
            "options": ["have lived", "live", "lived", "am living"]},
    "translate_fr_en": {"instruction": "Traduisez.", "prompt": "J'ai fini.", "answer": "I have finished.", "accepted_answers": ["I've finished."], "options": []},
    "translate_en_fr": {"instruction": "Traduisez.", "prompt": "I have finished.", "answer": "J'ai fini.", "accepted_answers": ["J'ai terminé."], "options": []},
    "conjugate": {"instruction": "Conjuguez.", "prompt": "he / (to eat) / present perfect", "answer": "he has eaten", "accepted_answers": [], "options": []},
    "correct": {"instruction": "Corrigez.", "prompt": "He have seen it.", "answer": "He has seen it.", "accepted_answers": [], "options": []},
    "build": {"instruction": "Remettez dans l'ordre.", "prompt": "seen / I / it / have", "answer": "I have seen it.", "accepted_answers": [], "options": []},
    "rephrase": {"instruction": "Mettez au passif.", "prompt": "Tom wrote the letter.", "answer": "The letter was written by Tom.", "accepted_answers": [], "options": []},
}


LESSON_ITEMS = {
    "n1": [
        {"format": "gap", "instruction": "Complétez avec le cas possessif.", "prompt": "This is ____ (Tom) bike.",
         "answer": "Tom's", "accepted_answers": [], "options": [], "skill": "apply", "difficulty": 1},
        {"format": "mcq", "instruction": "Choisissez la bonne forme.", "prompt": "Where is ____ car?",
         "answer": "my father's", "accepted_answers": [], "options": ["my father's", "my fathers", "my father"],
         "skill": "recognize", "difficulty": 1},
        {"format": "translate_fr_en", "instruction": "Traduisez avec le cas possessif.",
         "prompt": "Le livre de Paul est sur la table.", "answer": "Paul's book is on the table.",
         "accepted_answers": ["Paul's book is on the table"], "options": [], "skill": "produce", "difficulty": 3},
    ],
    "n2": [
        {"format": "gap", "instruction": "Complétez (nom pluriel).", "prompt": "The ____ (girls) bedroom is upstairs.",
         "answer": "girls'", "accepted_answers": [], "options": [], "skill": "apply", "difficulty": 2},
        {"format": "correct", "instruction": "Corrigez l'erreur.", "prompt": "My parents's house is big.",
         "answer": "My parents' house is big.", "accepted_answers": [], "options": [], "skill": "apply", "difficulty": 2},
        {"format": "situation", "instruction": "Écrivez une phrase.",
         "prompt": "Your two brothers share a room. Describe it with the possessive case.",
         "answer": "My brothers' room is messy.", "accepted_answers": [], "options": [], "skill": "produce", "difficulty": 3},
    ],
}


def _lesson_analysis(text, images):
    blob = b"".join(images)
    pages = list(range(1, len(images) + 1))
    a = {"is_english_lesson": b"NOTENGLISH" not in blob, "title": "Le cas possessif (génitif)",
         "subject_fr": "Le génitif 's", "summary_fr": "Former le cas possessif avec 's ou s'.",
         "pages": [{"page": p, "legibility": "good", "content_fr": "Règles du génitif", "orientation_note_fr": ""} for p in pages],
         "notions": [
             {"id": "n1", "name": "Génitif singulier 's", "rule_fr": "Possesseur + 's + objet possédé.",
              "forms": ["Tom's bike"], "examples": ["Tom's bike", "my sister's dog"], "exceptions": [],
              "source_pages": [1], "from_handwriting": False},
             {"id": "n2", "name": "Pluriel en s : apostrophe seule", "rule_fr": "Nom pluriel en -s : on ajoute seulement '.",
              "forms": ["the girls' room"], "examples": ["my parents' house"], "exceptions": ["children's"],
              "source_pages": [len(pages)], "from_handwriting": False}],
         "tables": [{"title": "Formation", "headers": ["Possesseur", "Forme"],
                     "rows": [{"cells": ["singulier", "'s"]}, {"cells": ["pluriel en s", "'"]}]}],
         "vocabulary": [{"en": "bedroom", "fr": "chambre"}], "course_exercises": ["Exercice 1 : complétez"],
         "teacher_notes": [], "expectations": [
             {"skill": "use", "text_fr": "Former le génitif correctement", "basis": "explicit", "evidence_fr": "Exercice 1"},
             {"skill": "exceptions", "text_fr": "Connaître children's", "basis": "inferred", "evidence_fr": "Encadré"}],
         "expectations_clarity": "clear", "expectations_note_fr": "", "unreadable": [], "additions": [
             {"text_fr": "Avec deux possesseurs : John and Mary's house.", "reason_fr": "Absent du cours mais utile"}]}
    if b"BLURRY" in blob:
        a["unreadable"].append({"page": len(pages), "location_fr": "bas de la page", "impact_fr": "un exemple manque"})
        a["pages"][-1]["legibility"] = "partial"
    if b"HANDWRITTEN" in blob:
        a["teacher_notes"].append("À savoir pour le contrôle de vendredi")
        a["notions"].append({"id": "n3", "name": "Note manuscrite : children's", "rule_fr": "Pluriel irrégulier + 's.",
                             "forms": ["the children's toys"], "examples": [], "exceptions": [], "source_pages": [1],
                             "from_handwriting": True})
    if b"ROTATED" in blob:
        a["pages"][0]["orientation_note_fr"] = "Page tournée de 90°"
    if "RE-SCANNED" in text:
        a["summary_fr"] += " (page réanalysée)"
    return a


def _lesson_exercises(text):
    final = "FINAL EVALUATION" in text
    count = int((re.search(r"(\d+) exercises", text) or [0, 6])[1])
    notions = re.search(r"Target notions: ([\w, ]+)\.", text)
    ids = [n.strip() for n in notions.group(1).split(",")] if notions and not final else ["n1", "n2"]
    pool = [dict(e, notion_id=n) for n in ids for e in LESSON_ITEMS.get(n, LESSON_ITEMS["n1"])]
    out = []
    for i in range(count):
        e = dict(pool[i % len(pool)])
        e.update({"explanation_fr": f"Règle du cours appliquée ({e['notion_id']}).", "extra_example": "Anna's cat. (Le chat d'Anna.)",
                  "grading_focus": "apostrophe et s"})
        if i >= len(pool):
            e["prompt"] = e["prompt"] + f" ({i})"
        out.append(e)
    return {"intro_fr": "Rappel : le possesseur prend 's." + (" (remédiation)" if "REMEDIATION" in text else ""),
            "exercises": out}


def build_response(schema, prompt_text, system_text, contents, images=()):
    props = (schema or {}).get("properties", {})
    if "notions" in props and "expectations" in props:
        return _lesson_analysis(prompt_text, images)
    if "steps" in props and "warnings_fr" in props:
        return {"objective_fr": "Maîtriser le génitif.", "warnings_fr": [],
                "steps": [{"title_fr": "Comprendre la règle", "aim_fr": "Former le génitif", "kind": "learn",
                           "notions": ["n1", "n2"], "formats": ["gap", "mcq"], "difficulty": 1, "count": 4},
                          {"title_fr": "Appliquer", "aim_fr": "Utiliser le génitif", "kind": "practice",
                           "notions": ["n1", "n2", "zz"], "formats": ["correct", "translate_fr_en"], "difficulty": 2,
                           "count": 4}]}
    if "intro_fr" in props and "exercises" in props:
        return _lesson_exercises(prompt_text)
    if "error_type" in props:
        m = re.search(r'Learner\'s answer: "(.*)"', prompt_text)
        ans = (m.group(1) if m else "").strip()
        low = ans.lower()
        ok = "wrong" not in low and ("'" in ans or "’" in ans)
        etype = "none" if ok else "grammar"
        if ok and "naturally" in low:
            etype = "unnatural"
        return {"correct": ok, "error_type": etype, "confidence": "low" if "unsure" in low else "high",
                "feedback_fr": "Formulation différente mais correcte." if ok else "L'apostrophe du génitif manque.",
                "corrected_answer": ans if ok else "Paul's book is on the table.",
                "rework_fr": "" if ok else "Place de l'apostrophe"}
    if "reply" in props:
        last = contents[-1]["parts"][0]["text"] if contents else ""
        corrections = []
        if "goed" in last:
            corrections.append({"original": "goed", "corrected": "went", "category": "tense",
                                "explanation_fr": "Go est irrégulier : go – went – gone.", "example": "I went home."})
        if "I has" in last:
            corrections.append({"original": "I has", "corrected": "I have", "category": "grammar",
                                "explanation_fr": "Avec I, on utilise have.", "example": "I have a dog."})
        n_turns = sum(1 for c in contents if c["role"] == "user")
        remembered = "Paris" if any("Paris" in c["parts"][0]["text"] for c in contents) else "that"
        return {"reply": f"That's interesting! Tell me more about {remembered}. (turn {n_turns})",
                "corrections": corrections, "better_version": "I went to Paris." if corrections else "",
                "level_estimate": "B1"}
    if "exercises" in props:
        count = int((re.search(r"Create (\d+)", prompt_text) or [0, 6])[1])
        fmts = re.findall(r"^- (\w+):", prompt_text, re.M) or ["gap"]
        out = []
        for i in range(count):
            f = fmts[i % len(fmts)]
            ex = dict(FORMATS_SAMPLE.get(f, FORMATS_SAMPLE["gap"]))
            ex.update({"format": f, "explanation_fr": f"Explication {i}.", "extra_example": f"Example {i}. (Exemple {i}.)"})
            out.append(ex)
        return {"exercises": out}
    if "correct" in props and "feedback_fr" in props:
        m = re.search(r'Learner\'s answer: "(.*)"', prompt_text)
        ans = m.group(1) if m else ""
        ok = len(ans) > 3 and "wrong" not in ans.lower()
        return {"correct": ok, "feedback_fr": "Bonne formulation." if ok else "Le temps est incorrect.",
                "corrected_answer": ans if ok else "I have finished."}
    if "results" in props:
        n = len(re.findall(r"^\[\d+\]", prompt_text, re.M))
        return {"results": [{"index": i, "correct": True, "feedback_fr": "Réponse juste."} for i in range(n)]}
    if "recurring_errors" in props:
        return {"summary_fr": "Bonne conversation.", "strengths_fr": ["Vocabulaire varié"],
                "recurring_errors": [{"pattern_fr": "Verbes irréguliers", "explanation_fr": "go – went – gone",
                                      "examples": ["goed → went"]}],
                "vocabulary": [{"word": "sightseeing", "translation": "tourisme", "example": "We went sightseeing."}],
                "advice_fr": "Révisez les verbes irréguliers.", "level_estimate": "B1"}
    if "suggestions" in props:
        return {"suggestions": [{"en": "I love travelling.", "fr": "J'adore voyager."},
                                {"en": "I went to Spain last year.", "fr": "Je suis allé en Espagne l'an dernier."}]}
    if "translation" in props and "notes_fr" in props:
        return {"translation": "C'est intéressant !", "notes_fr": ""}
    if "words" in props:
        return {"words": [{"word": "wanderlust", "ipa": "/ˈwɒndəlʌst/", "pos": "nom", "translation": "envie de voyager",
                           "example": "Her wanderlust took her everywhere.", "example_fr": "Son envie de voyager l'a menée partout.",
                           "synonyms": [], "collocations": ["a sense of wanderlust"], "level": "C1"},
                          {"word": "to unwind", "ipa": "/ʌnˈwaɪnd/", "pos": "verbe", "translation": "se détendre",
                           "example": "I unwind by reading.", "example_fr": "Je me détends en lisant.",
                           "synonyms": ["to relax"], "collocations": ["unwind after work"], "level": "B2"}]}
    if "ipa" in props and "word" in props:
        w = re.search(r"'([^']+)'", prompt_text)
        return {"word": w.group(1) if w else "word", "ipa": "/test/", "pos": "nom", "translation": "mot test",
                "example": "This is an example.", "example_fr": "Ceci est un exemple.", "synonyms": ["term"],
                "collocations": [], "level": "B1"}
    if "lines" in props:
        return {"title": "At the Bakery", "context_fr": "Un client achète du pain.",
                "speakers": [{"name": "Anna", "gender": "female"}, {"name": "Tom", "gender": "male"}],
                "lines": [{"speaker": "Anna", "text": "Good morning! What would you like?"},
                          {"speaker": "Tom", "text": "Two croissants, please."}],
                "glossary": [{"word": "would like", "meaning_fr": "voudrais", "note": ""}],
                "questions": [{"type": "mcq", "skill": "comprehension", "question": "What does Tom buy?",
                               "options": ["Bread", "Two croissants", "A cake"], "answer": "Two croissants",
                               "explanation_fr": "« Two croissants, please. »"}]}
    if "glossary" in props and "text" in props:
        return {"title": "A Day in Space", "text": "Astronauts sleep in bags.\n\nThey float all day.",
                "summary_fr": "La vie des astronautes.",
                "glossary": [{"word": "float", "meaning_fr": "flotter", "note": ""}],
                "questions": [{"type": "mcq", "skill": "comprehension", "question": "Where do astronauts sleep?",
                               "options": ["In beds", "In bags", "On the floor"], "answer": "In bags", "explanation_fr": "« sleep in bags »"},
                              {"type": "true_false", "skill": "comprehension", "question": "They float.", "options": ["True", "False"],
                               "answer": "True", "explanation_fr": "« They float »"},
                              {"type": "open", "skill": "vocabulary", "question": "What does 'float' mean?", "options": [],
                               "answer": "To stay in the air without falling.", "explanation_fr": "float = flotter"}]}
    if "sentences" in props:
        return {"sentences": [{"en": "The weather is lovely today.", "fr": "Il fait beau aujourd'hui.", "focus": "th"},
                              {"en": "I think it will rain.", "fr": "Je pense qu'il va pleuvoir.", "focus": "th"}]}
    return None


class FakeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, status, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _gate(self):
        key = self.headers.get("x-goog-api-key", "")
        self.server.requests.append({"path": self.path, "key_in_url": "key=" in self.path})
        if not key:
            self._json(403, {"error": {"code": 403, "message": "Method doesn't allow unregistered callers.", "status": "PERMISSION_DENIED"}})
            return False
        if key.startswith("AIzaBAD"):
            self._json(400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}})
            return False
        if key.startswith("AIzaQUOTA"):
            self._json(429, {"error": {"code": 429, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED",
                                       "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "7s"}]}})
            return False
        if key.startswith("AIzaDOWN"):
            self._json(503, {"error": {"code": 503, "message": "The model is overloaded.", "status": "UNAVAILABLE"}})
            return False
        if key.startswith("AIzaSLOW"):
            time.sleep(3)
        return True

    def do_GET(self):
        if not self._gate():
            return
        if self.path.startswith("/models"):
            return self._json(200, {"models": [
                {"name": "models/gemini-flash-latest", "displayName": "Gemini Flash Latest", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-2.5-flash", "displayName": "Gemini 2.5 Flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "displayName": "Embedding", "supportedGenerationMethods": ["embedContent"]},
            ]})
        self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if not self._gate():
            return
        m = re.match(r"/models/([^:]+):generateContent", self.path)
        if not m:
            return self._json(404, {"error": {"message": "not found"}})
        model = m.group(1)
        self.server.models_called.append(model)
        key = self.headers.get("x-goog-api-key", "")
        if key.startswith(("AIzaBUSY", "AIzaGONE")) and model == "gemini-flash-latest":
            return self._json(503, {"error": {"code": 503, "message": "This model is currently experiencing high demand.", "status": "UNAVAILABLE"}})
        if key.startswith("AIzaGONE") and model == "gemini-3-flash-preview":
            return self._json(404, {"error": {"code": 404, "message": "This model is no longer available to new users.", "status": "NOT_FOUND"}})
        if model == "gemini-unknown":
            return self._json(404, {"error": {"code": 404, "message": "models/gemini-unknown is not found", "status": "NOT_FOUND"}})
        gen = body.get("generationConfig", {})
        if "thinkingLevel" in json.dumps(gen.get("thinkingConfig", {})) and model.startswith("gemini-2.5"):
            return self._json(400, {"error": {"code": 400, "message": "thinking_level is not supported by this model.", "status": "INVALID_ARGUMENT"}})
        self.server.bodies.append(body)
        contents = body.get("contents", [])
        last_parts = contents[-1]["parts"] if contents else []
        prompt_text = "\n".join(p.get("text", "") for p in last_parts if "text" in p)
        images = [base64.b64decode(p["inline_data"]["data"]) for c in contents for p in c["parts"] if "inline_data" in p]
        self.server.image_counts.append(len(images))
        system_text = ((body.get("systemInstruction") or {}).get("parts") or [{}])[0].get("text", "")
        schema = gen.get("responseSchema")
        if schema:
            obj = build_response(schema, prompt_text, system_text, contents, images)
            text = json.dumps(obj if obj is not None else {})
        else:
            text = "OK" if "Say OK" in prompt_text else "Summary: the learner talked about Paris."
        self._json(200, {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}]})


def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), FakeHandler)
    srv.requests = []
    srv.bodies = []
    srv.models_called = []
    srv.image_counts = []  # nombre d'images reçues par requête generateContent
    srv.handle_error = lambda *a: None  # client parti (test de délai dépassé) : sans intérêt
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    import sys
    s = start(int(sys.argv[1]) if len(sys.argv) > 1 else 47999)
    print(f"Fake Gemini on http://127.0.0.1:{s.server_address[1]}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
