"""Serveur HTTP local (127.0.0.1 uniquement) : API JSON + fichiers de l'interface.

Sécurité :
- écoute seulement sur 127.0.0.1 ;
- vérifie l'en-tête Host (protection contre le « DNS rebinding ») ;
- exige l'en-tête X-Requested-With sur toute requête qui modifie des données
  (une page web tierce ne peut pas l'envoyer sans autorisation CORS, jamais accordée) ;
- la clé API ne quitte jamais ce processus et n'est jamais journalisée.
"""
import json
import logging
import mimetypes
import os
import re
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .config import APP_NAME, VERSION, WEB_DIR
from .core import ApiError, Coach
from .gemini import GeminiError
from .lessons import BinaryResponse
from .updater import Updater, UpdateError

log = logging.getLogger("englishlearning")

MAX_BODY = 25 * 1024 * 1024
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "EnglishCoach"


def build_routes(c: Coach, updater: Updater):
    """(méthode, motif, fonction(match, query, body) -> dict)"""
    def i(m, k=1):
        return int(m.group(k))

    return [
        ("GET", r"/api/health", lambda m, q, b: {"app": APP_NAME, "version": VERSION, "ok": True}),
        ("GET", r"/api/state", lambda m, q, b: c.state()),
        ("POST", r"/api/settings", lambda m, q, b: c.update_settings(b)),
        ("POST", r"/api/heartbeat", lambda m, q, b: c.heartbeat(b.get("active_seconds", 0))),
        ("POST", r"/api/session/start", lambda m, q, b: c.start_session(b.get("kind", ""), b.get("title", ""))),
        # IA
        ("POST", r"/api/ai/key", lambda m, q, b: c.set_api_key(b.get("key", ""))),
        ("GET", r"/api/ai/models", lambda m, q, b: c.list_models(q.get("refresh") == "1")),
        ("POST", r"/api/ai/model", lambda m, q, b: c.set_model(b.get("model", ""))),
        ("POST", r"/api/ai/test", lambda m, q, b: c.test_ai()),
        ("POST", r"/api/translate", lambda m, q, b: c.translate(b.get("text", ""))),
        # tableau de bord / statistiques / parcours
        ("GET", r"/api/dashboard", lambda m, q, b: c.dashboard()),
        ("GET", r"/api/stats", lambda m, q, b: c.stats()),
        ("GET", r"/api/path", lambda m, q, b: {"path": c.path_progress(q.get("level")), "plan": c.daily_plan(),
                                               "level": c.level_estimate(), "today": c.today_summary(),
                                               "weak": c.weak_points(6),
                                               "placements": c.db.q("SELECT ts, level, details FROM placements ORDER BY id DESC LIMIT 5")}),
        # test de niveau
        ("POST", r"/api/placement/step", lambda m, q, b: c.placement_step(b.get("start_level"), b.get("answers") or [])),
        # grammaire / exercices
        ("GET", r"/api/grammar/topics", lambda m, q, b: c.grammar_topics()),
        ("GET", r"/api/grammar/topic/([a-z_]+)", lambda m, q, b: c.grammar_topic(m.group(1))),
        ("GET", r"/api/grammar/topic/([a-z_]+)/builtin", lambda m, q, b: c.builtin_exercises(m.group(1), int(q.get("count", 8)))),
        ("POST", r"/api/grammar/topic/([a-z_]+)/generate",
         lambda m, q, b: c.generate_exercises(m.group(1), b.get("formats"), b.get("count", 6), b.get("level"))),
        ("POST", r"/api/exercise/check", lambda m, q, b: c.check_answer(str(b.get("item_id", "")), b.get("answer", ""),
                                                                         b.get("session_id"))),
        ("POST", r"/api/exercise/override", lambda m, q, b: c.override_attempt(int(b.get("attempt_id", 0)))),
        ("GET", r"/api/mistakes", lambda m, q, b: c.mistakes()),
        ("GET", r"/api/mistakes/practice", lambda m, q, b: c.mistakes_practice(int(q.get("count", 10)))),
        # vocabulaire
        ("GET", r"/api/vocab/categories", lambda m, q, b: c.vocab_categories()),
        ("GET", r"/api/vocab/category/([a-z_]+)", lambda m, q, b: c.vocab_words(m.group(1))),
        ("GET", r"/api/vocab/discover/([a-z_]+)", lambda m, q, b: c.vocab_discover(m.group(1), int(q.get("count", 5)))),
        ("POST", r"/api/vocab/ai-words", lambda m, q, b: c.ai_words(b.get("category", "custom"), b.get("count", 8),
                                                                     b.get("theme", ""))),
        ("POST", r"/api/vocab/enrich", lambda m, q, b: c.enrich_word(b.get("word", ""), b.get("translation", ""))),
        ("GET", r"/api/vocab/deck", lambda m, q, b: c.deck()),
        ("GET", r"/api/vocab/due", lambda m, q, b: c.due_cards(int(q.get("limit", 30)))),
        ("POST", r"/api/vocab/cards", lambda m, q, b: c.add_card(b)),
        ("POST", r"/api/vocab/cards/(\d+)", lambda m, q, b: c.update_card(i(m), b)),
        ("DELETE", r"/api/vocab/cards/(\d+)", lambda m, q, b: c.delete_card(i(m))),
        ("POST", r"/api/vocab/cards/(\d+)/review", lambda m, q, b: c.review_card(i(m), b.get("grade"), b.get("session_id"))),
        ("GET", r"/api/vocab/irregular-quiz", lambda m, q, b: c.irregular_quiz(int(q.get("count", 10)))),
        # lecture
        ("GET", r"/api/reading", lambda m, q, b: c.reading_list()),
        ("GET", r"/api/reading/([\w:]+)", lambda m, q, b: c.reading_get(m.group(1))),
        ("POST", r"/api/reading/generate", lambda m, q, b: c.reading_generate(b.get("level"), b.get("type"), b.get("topic"))),
        ("POST", r"/api/reading/([\w:]+)/submit", lambda m, q, b: c.reading_submit(m.group(1), b.get("answers"))),
        # écoute / oral
        ("GET", r"/api/listening", lambda m, q, b: c.listening_home()),
        ("GET", r"/api/listening/dictation", lambda m, q, b: c.dictation_set(q.get("level"), int(q.get("count", 6)))),
        ("GET", r"/api/listening/pronunciation", lambda m, q, b: c.pronunciation_set(q.get("level"))),
        ("POST", r"/api/listening/ai-sentences", lambda m, q, b: c.ai_sentences(b.get("level"), b.get("purpose"),
                                                                                 b.get("count", 6))),
        ("POST", r"/api/listening/record", lambda m, q, b: c.record_speech(b.get("kind"), b.get("expected"),
                                                                            b.get("answer"), b.get("level"),
                                                                            b.get("alternatives"))),
        ("GET", r"/api/listening/dialogue/([\w:]+)", lambda m, q, b: c.dialogue_get(m.group(1))),
        ("POST", r"/api/listening/dialogue/generate", lambda m, q, b: c.dialogue_generate(b.get("level"), b.get("situation"))),
        ("POST", r"/api/listening/dialogue/([\w:]+)/submit",
         lambda m, q, b: c.reading_submit(m.group(1), b.get("answers"), kind="dialogue")),
        # conversation
        ("GET", r"/api/chat", lambda m, q, b: c.chat_sessions()),
        ("POST", r"/api/chat", lambda m, q, b: c.chat_create(b.get("mode"), b.get("persona"), b.get("topic"), b.get("level"))),
        ("GET", r"/api/chat/(\d+)", lambda m, q, b: c.chat_get(i(m))),
        ("POST", r"/api/chat/(\d+)", lambda m, q, b: c.chat_update(i(m), b)),
        ("DELETE", r"/api/chat/(\d+)", lambda m, q, b: c.chat_delete(i(m))),
        ("POST", r"/api/chat/(\d+)/message", lambda m, q, b: c.chat_send(i(m), b.get("text", ""))),
        ("POST", r"/api/chat/(\d+)/retry", lambda m, q, b: c.chat_retry(i(m))),
        ("POST", r"/api/chat/(\d+)/recap", lambda m, q, b: c.chat_recap(i(m))),
        ("POST", r"/api/chat/(\d+)/hint", lambda m, q, b: c.chat_hint(i(m))),
        # mes cours
        ("GET", r"/api/lessons", lambda m, q, b: c.lessons.list()),
        ("POST", r"/api/lessons", lambda m, q, b: c.lessons.create(b.get("title", ""))),
        ("GET", r"/api/lessons/(\d+)", lambda m, q, b: c.lessons.get(i(m))),
        ("DELETE", r"/api/lessons/(\d+)", lambda m, q, b: c.lessons.delete(i(m))),
        ("POST", r"/api/lessons/(\d+)/title", lambda m, q, b: c.lessons.rename(i(m), b.get("title", ""))),
        ("POST", r"/api/lessons/(\d+)/pages", lambda m, q, b: c.lessons.add_page(i(m), b)),
        ("POST", r"/api/lessons/(\d+)/pages/order", lambda m, q, b: c.lessons.reorder(i(m), b.get("ids"))),
        ("POST", r"/api/lessons/(\d+)/pages/(\d+)", lambda m, q, b: c.lessons.replace_page(i(m), i(m, 2), b)),
        ("DELETE", r"/api/lessons/(\d+)/pages/(\d+)", lambda m, q, b: c.lessons.delete_page(i(m), i(m, 2))),
        ("GET", r"/api/lessons/(\d+)/pages/(\d+)/image", lambda m, q, b: c.lessons.page_image(i(m), i(m, 2))),
        ("POST", r"/api/lessons/(\d+)/analyze", lambda m, q, b: c.lessons.analyze(i(m), b.get("page_id"))),
        ("POST", r"/api/lessons/(\d+)/review", lambda m, q, b: c.lessons.save_review(i(m), b)),
        ("POST", r"/api/lessons/(\d+)/goal", lambda m, q, b: c.lessons.set_goal(i(m), b)),
        ("POST", r"/api/lessons/(\d+)/plan", lambda m, q, b: c.lessons.generate_plan(i(m))),
        ("POST", r"/api/lessons/(\d+)/steps/(\d+)/start",
         lambda m, q, b: c.lessons.start_step(i(m), i(m, 2), bool(b.get("regenerate")))),
        ("POST", r"/api/lessons/(\d+)/steps/(\d+)/finish", lambda m, q, b: c.lessons.finish_step(i(m), i(m, 2))),
        ("POST", r"/api/lessons/(\d+)/check", lambda m, q, b: c.lessons.check(i(m), b.get("item_id", ""), b.get("answer", ""),
                                                                              b.get("session_id"))),
        ("POST", r"/api/lessons/(\d+)/revision", lambda m, q, b: c.lessons.revision(i(m))),
        ("POST", r"/api/lessons/(\d+)/restart", lambda m, q, b: c.lessons.restart(i(m))),
        # mise à jour
        ("GET", r"/api/update", lambda m, q, b: updater.check(q.get("refresh") == "1")),
        # données
        ("GET", r"/api/data/export", lambda m, q, b: c.export()),
        ("POST", r"/api/data/import", lambda m, q, b: c.import_data(b)),
        ("POST", r"/api/data/reset", lambda m, q, b: c.reset() if b.get("confirm") == "RESET" else
         (_ for _ in ()).throw(ApiError(400, "Confirmation manquante"))),
    ]


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, addr, coach, idle_timeout=None, updater=None):
        super().__init__(addr, Handler)
        self.coach = coach
        self.updater = updater or Updater()
        self.restart = False  # vrai après une mise à jour : main() relance l'application
        self.routes = [(m, re.compile("^" + p + "$"), f) for m, p, f in build_routes(coach, self.updater)]
        self.routes.append(("POST", re.compile("^/api/update/install$"), lambda m, q, b: self.install_update()))
        self.idle_timeout = idle_timeout
        self.last_seen = time.time()
        self.client_seen = False
        self.started = time.time()

    @property
    def port(self):
        return self.server_address[1]

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError)):
            return  # fenêtre fermée pendant une requête : normal
        log.error("Erreur réseau locale : %s", type(exc).__name__)

    def touch(self):
        self.last_seen = time.time()
        self.client_seen = True

    def bye(self):
        # La fenêtre se ferme : arrêt rapide si aucun nouveau signe de vie (rechargement de page).
        if self.idle_timeout:
            self.last_seen = time.time() - self.idle_timeout + 12

    def install_update(self):
        try:
            version = self.updater.apply()
        except UpdateError as e:
            raise ApiError(409, str(e)) from e
        self.restart = True
        threading.Timer(0.5, self.shutdown).start()  # laisse partir la réponse
        return {"ok": True, "version": version}

    def watchdog(self):
        while True:
            time.sleep(5)
            if not self.idle_timeout:
                continue
            now = time.time()
            if self.client_seen and now - self.last_seen > self.idle_timeout:
                log.info("Aucune fenêtre ouverte : arrêt.")
                break
            if not self.client_seen and now - self.started > 600:
                log.info("Aucun client en 10 minutes : arrêt.")
                break
        threading.Thread(target=self.shutdown, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server_version = "EnglishCoach/" + VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # pas de journal des requêtes (évite toute fuite)
        pass

    # ------------------------------------------------------------ helpers
    def _send(self, status, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if "Cache-Control" not in (extra or {}):
            self.send_header("Cache-Control", "no-store" if ctype.startswith("application/json") else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _host_ok(self):
        host = (self.headers.get("Host") or "").lower()
        port = self.server.port
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.port
        return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

    # ------------------------------------------------------------ verbes
    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_OPTIONS(self):
        self._send(405, {"error": {"message": "Méthode non autorisée"}})

    def _dispatch(self, method):
        if not self._host_ok():
            return self._send(403, {"error": {"message": "Hôte non autorisé"}})
        url = urlparse(self.path)
        if url.path.startswith("/api/"):
            return self._api(method, url)
        if method != "GET":
            return self._send(405, {"error": {"message": "Méthode non autorisée"}})
        return self._static(url.path)

    def _api(self, method, url):
        srv = self.server
        raw = b""
        if method in ("POST", "DELETE"):
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self.close_connection = True
                return self._send(413, {"error": {"message": "Données trop volumineuses"}})
            raw = self.rfile.read(length) if length else b""
        if url.path == "/api/bye":  # envoyé par navigator.sendBeacon (pas d'en-tête personnalisé possible)
            if self.headers.get("Origin") and not self._origin_ok():
                return self._send(403, {"error": {"message": "Requête refusée"}})
            srv.bye()
            return self._send(200, {"ok": True})
        if method != "GET":
            if self.headers.get(CSRF_HEADER) != CSRF_VALUE or not self._origin_ok():
                return self._send(403, {"error": {"message": "Requête refusée"}})
        srv.touch()
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        body = {}
        if method in ("POST", "DELETE"):
            if raw:
                try:
                    body = json.loads(raw.decode("utf-8"))
                except ValueError:
                    return self._send(400, {"error": {"message": "JSON invalide"}})
                if not isinstance(body, dict):
                    return self._send(400, {"error": {"message": "JSON invalide"}})
        path_found = False
        for m, rx, fn in srv.routes:
            match = rx.match(url.path)
            if not match:
                continue
            path_found = True
            if m != method:
                continue
            try:
                result = fn(match, query, body)
                if isinstance(result, BinaryResponse):
                    # Image d'un cours : réservée à la fenêtre de l'application (une page tierce ne peut pas l'afficher).
                    if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
                        return self._send(403, {"error": {"message": "Requête refusée"}})
                    return self._send(200, result.data, result.ctype,
                                      {"Cache-Control": "private, no-store", "Content-Disposition": "inline"})
                return self._send(200, result if result is not None else {"ok": True})
            except GeminiError as e:
                return self._send(503, {"error": {"type": "ai", **e.to_dict()}})
            except ApiError as e:
                return self._send(e.status, {"error": {"code": e.code, "message": e.message}})
            except (ValueError, TypeError, KeyError) as e:
                log.warning("Requête invalide %s %s: %s", method, url.path, type(e).__name__)
                return self._send(400, {"error": {"message": "Requête invalide"}})
            except Exception:
                log.error("Erreur interne %s %s\n%s", method, url.path, traceback.format_exc())
                return self._send(500, {"error": {"message": "Erreur interne de l'application"}})
        return self._send(405 if path_found else 404, {"error": {"message": "Introuvable"}})

    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        rel = os.path.normpath(path.lstrip("/")).replace("\\", "/")
        if rel.startswith("..") or os.path.isabs(rel):
            return self._send(404, "Not found", "text/plain")
        full = os.path.join(WEB_DIR, rel)
        if not os.path.isfile(full):
            return self._send(404, "Not found", "text/plain")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        if full.endswith(".js"):
            ctype = "text/javascript; charset=utf-8"
        with open(full, "rb") as f:
            data = f.read()
        extra = {}
        if full.endswith("index.html"):
            extra["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                                "script-src 'self'; connect-src 'self'; media-src 'self' blob: data:")
        return self._send(200, data, ctype, extra)


def make_server(coach, port, idle_timeout=None, updater=None):
    return AppServer(("127.0.0.1", port), coach, idle_timeout=idle_timeout, updater=updater)
