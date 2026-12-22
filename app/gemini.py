"""Client minimal de l'API Google Gemini (REST, bibliothèque standard uniquement).

- La clé est envoyée dans l'en-tête x-goog-api-key (jamais dans l'URL, jamais journalisée).
- Toutes les erreurs sont converties en GeminiError avec un message clair en français.
"""
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def check_base_url(url):
    """La clé ne part que vers l'API officielle de Google, ou vers un faux serveur local (tests)."""
    url = (url or "").rstrip("/")
    if url == BASE_URL:
        return url
    parts = urllib.parse.urlsplit(url)
    if parts.scheme in ("http", "https") and parts.hostname in _LOCAL_HOSTS:
        return url
    raise ValueError("Adresse Gemini refusée : seule l'API officielle de Google (ou un serveur local de test) "
                     "peut recevoir la clé.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse toute redirection : l'en-tête contenant la clé ne doit jamais être renvoyé ailleurs."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)
# Modèles de secours, par ordre de préférence, si le modèle choisi est saturé ou hors quota.
FALLBACK_MODELS = ("gemini-flash-latest", "gemini-3-flash-preview", "gemini-flash-lite-latest", "gemini-3.1-flash-lite",
                   "gemini-2.5-flash", "gemini-2.5-flash-lite")
MAX_MODEL_TRIES = 4      # modèles réellement essayés (saturés / hors quota) avant d'abandonner
AVOID_SECONDS = 300      # durée pendant laquelle un modèle saturé est évité


class GeminiError(Exception):
    MESSAGES = {
        "no_key": "Aucune clé API Gemini n'est configurée. Ajoutez-la dans Paramètres pour activer les fonctions IA.",
        "invalid_key": "La clé API Gemini est refusée (invalide, révoquée ou sans accès). Vérifiez-la dans Paramètres.",
        "quota": "Quota Gemini atteint (trop de requêtes). Patientez un peu avant de réessayer.",
        "overloaded": "Le service Gemini est momentanément surchargé ou indisponible. Réessayez dans quelques instants.",
        "network": "Impossible de joindre Gemini : vérifiez votre connexion Internet.",
        "timeout": "Gemini met trop de temps à répondre. Réessayez.",
        "blocked": "Gemini a refusé de générer cette réponse (filtre de sécurité). Reformulez votre message.",
        "bad_response": "Gemini a renvoyé une réponse inattendue. Réessayez.",
        "model_not_found": "Le modèle Gemini choisi n'existe pas ou plus. Choisissez-en un autre dans Paramètres.",
        "bad_request": "Requête refusée par Gemini.",
    }

    def __init__(self, code, detail="", retry_after=None):
        self.code = code
        self.detail = detail
        self.retry_after = retry_after
        msg = self.MESSAGES.get(code, "Erreur Gemini.")
        if code == "quota" and retry_after:
            if retry_after >= 3600:
                msg = ("Quota quotidien gratuit de Gemini atteint pour aujourd'hui. Il sera rétabli dans environ "
                       f"{round(retry_after / 3600)} h. Les fonctions sans IA restent disponibles.")
            elif retry_after >= 90:
                msg += f" (environ {round(retry_after / 60)} min)"
            else:
                msg += f" (environ {int(retry_after)} s)"
        self.message = msg
        super().__init__(f"{code}: {msg}")

    def to_dict(self):
        return {"code": self.code, "message": self.message, "retry_after": self.retry_after}


def _model_family(model):
    """Renvoie la stratégie de 'thinking' adaptée au modèle (latence réduite)."""
    m = model.lower()
    if re.search(r"gemini-(1\.|2\.0)", m):
        return None
    if "2.5" in m:
        if "pro" in m:
            return None  # le raisonnement ne peut pas être désactivé sur 2.5 Pro
        return {"thinkingBudget": 0}
    return {"thinkingLevel": "low"}  # Gemini 3+ et alias *-latest


class GeminiClient:
    def __init__(self, key_provider, model_provider, base_url=BASE_URL, timeout=90, available_provider=None):
        self._key = key_provider
        self._model = model_provider
        self._available = available_provider  # noms de modèles connus (liste des modèles), ou None
        self._avoid = {}  # modèle -> instant jusqu'auquel l'éviter (saturé / hors quota)
        self._dead = set()  # modèles de secours inexistants pour ce compte
        self.last_model = None
        self.base_url = check_base_url(base_url)
        self.timeout = timeout
        self._no_thinking = set()
        self._lock = threading.Lock()
        self.last_error = None
        self.last_ok = None
        self.stats = {"requests": 0, "errors": 0}

    # ------------------------------------------------------------ HTTP
    def _request(self, method, path, body=None, timeout=None):
        key = self._key()
        if not key:
            raise GeminiError("no_key")
        url = f"{self.base_url}/{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("x-goog-api-key", key)
        req.add_header("Content-Type", "application/json")
        try:
            with _OPENER.open(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise self._http_error(e)
        except (socket.timeout, TimeoutError):
            raise GeminiError("timeout")
        except urllib.error.URLError as e:
            if isinstance(getattr(e, "reason", None), (socket.timeout, TimeoutError)):
                raise GeminiError("timeout")
            raise GeminiError("network", str(getattr(e, "reason", "")))
        except (ConnectionError, OSError) as e:
            raise GeminiError("network", type(e).__name__)
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise GeminiError("bad_response", "invalid JSON from API")

    @staticmethod
    def _http_error(e):
        status = e.code
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:
            payload = {}
        finally:
            e.close()
        err = payload.get("error", {}) if isinstance(payload, dict) else {}
        message = str(err.get("message", ""))
        status_txt = str(err.get("status", ""))
        retry = None
        for d in err.get("details", []) or []:
            if isinstance(d, dict) and "retryDelay" in d:
                m = re.match(r"([\d.]+)s", str(d["retryDelay"]))
                if m:
                    retry = float(m.group(1))
        low = message.lower()
        if status == 429 or status_txt == "RESOURCE_EXHAUSTED":
            return GeminiError("quota", message[:200], retry)
        if status in (401, 403) or "api key not valid" in low or "api_key_invalid" in low:
            return GeminiError("invalid_key", message[:200])
        if status == 400 and ("api key" in low and ("invalid" in low or "expired" in low)):
            return GeminiError("invalid_key", message[:200])
        if status == 404:
            return GeminiError("model_not_found", message[:200])
        if status in (500, 502, 503, 504):
            return GeminiError("overloaded", message[:200])
        err_obj = GeminiError("bad_request", message[:300])
        err_obj.message = "Requête refusée par Gemini : " + (message[:200] or f"HTTP {status}")
        return err_obj

    # ------------------------------------------------------------ API publique
    def list_models(self):
        out, token = [], None
        for _ in range(5):
            path = "models?pageSize=200" + (f"&pageToken={token}" if token else "")
            data = self._request("GET", path, timeout=20)
            for m in data.get("models", []):
                name = m.get("name", "").replace("models/", "")
                methods = m.get("supportedGenerationMethods", [])
                if "generateContent" not in methods or not name.startswith("gemini"):
                    continue
                low = name.lower()
                if any(x in low for x in ("embedding", "tts", "image", "audio", "live", "robotics", "computer-use",
                                          "banana", "customtools", "nano")):
                    continue
                out.append({"name": name, "display": m.get("displayName", name)})
            token = data.get("nextPageToken")
            if not token:
                break
        return out

    def check(self):
        """Vérifie la clé (liste des modèles) ; renvoie la liste."""
        models = self.list_models()
        self.last_ok = time.time()
        self.last_error = None
        return models

    def generate(self, system, contents, schema=None, temperature=0.7, max_tokens=8192, timeout=None):
        """contents: liste [{'role': 'user'|'model', 'text': ...} ou {'role', 'parts': [...]}] ou chaîne."""
        if isinstance(contents, str):
            contents = [{"role": "user", "text": contents}]
        model = self._model()
        # Réponses courtes (conversation, correction, aide) : un modèle sain répond en < 15 s ;
        # au-delà, il est probablement saturé et mieux vaut basculer vite sur un autre.
        req_timeout = timeout or (min(self.timeout, 35) if max_tokens <= 4096 else self.timeout)
        gen = {"temperature": temperature, "maxOutputTokens": max_tokens}
        if schema is not None:
            gen["responseMimeType"] = "application/json"
            gen["responseSchema"] = schema
        # Un message peut fournir directement ses "parts" (texte + images inline_data, pour l'analyse de cours).
        body = {
            "contents": [{"role": c["role"], "parts": c["parts"] if "parts" in c else [{"text": c["text"]}]}
                         for c in contents],
            "generationConfig": gen,
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}

        # Modèle choisi d'abord ; s'il est saturé (503) ou hors quota (429, quotas par modèle),
        # bascule automatique vers un autre modèle Flash disponible.
        candidates = [m for m in self._fallbacks(model) if m not in self._dead]
        if model not in candidates:
            candidates.insert(0, model)
        now = time.time()
        preferred = [m for m in candidates if self._avoid.get(m, 0) <= now]
        candidates = preferred + [m for m in candidates if m not in preferred]
        first_error = None
        tries = 0
        for mdl in candidates:
            if tries >= MAX_MODEL_TRIES:
                break
            is_choice = mdl == model
            try:
                data = self._call(mdl, body, retries=2 if is_choice and tries == 0 else 1, timeout=req_timeout)
            except GeminiError as e:
                if e.code in ("overloaded", "quota"):
                    tries += 1
                    self._avoid[mdl] = time.time() + max(e.retry_after or 0, AVOID_SECONDS)
                    first_error = first_error or e
                    continue
                if not is_choice and e.code in ("model_not_found", "bad_request", "timeout", "bad_response"):
                    if e.code == "model_not_found":
                        self._dead.add(mdl)  # ex. modèle 2.5 refusé aux nouveaux comptes
                    else:
                        tries += 1
                        if e.code == "timeout":
                            self._avoid[mdl] = time.time() + AVOID_SECONDS
                    continue  # modèle de secours inutilisable : on garde l'erreur d'origine
                if is_choice and e.code == "timeout" and len(candidates) > 1:
                    tries += 1
                    self._avoid[mdl] = time.time() + AVOID_SECONDS
                    first_error = first_error or e
                    continue
                self.last_error = e.to_dict()
                raise
            text = self._extract_text(data)
            self.last_ok = time.time()
            self.last_error = None
            self.last_model = mdl
            return text
        self.last_error = first_error.to_dict()
        raise first_error

    def _fallbacks(self, model):
        """Modèle choisi, puis modèles Flash de secours (liste connue + modèles Flash disponibles)."""
        try:
            names = self._available() if self._available else None
        except Exception:
            names = None
        out = [model] + [m for m in FALLBACK_MODELS if m != model and (not names or m in names)]
        if names:
            def version(n):
                v = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
                return float(v.group(1)) if v else 0
            extra = sorted((n for n in names if "flash" in n and n not in out), key=version, reverse=True)
            out += extra
        return out

    def _call(self, model, body, retries, timeout=None):
        gen = dict(body["generationConfig"])
        thinking = None if model in self._no_thinking else _model_family(model)
        gen.pop("thinkingConfig", None)
        if thinking:
            gen["thinkingConfig"] = thinking
        body = dict(body, generationConfig=gen)
        attempts = 0
        while True:
            attempts += 1
            self.stats["requests"] += 1
            try:
                return self._request("POST", f"models/{model}:generateContent", body, timeout=timeout)
            except GeminiError as e:
                self.stats["errors"] += 1
                if e.code == "bad_request" and "thinking" in e.detail.lower() and "thinkingConfig" in gen:
                    self._no_thinking.add(model)
                    gen.pop("thinkingConfig", None)
                    continue
                if e.code == "overloaded" and attempts < retries:  # un délai dépassé : on passe au modèle suivant
                    time.sleep(1.5)
                    continue
                raise

    def generate_json(self, system, contents, schema, temperature=0.7, max_tokens=8192, timeout=None):
        last = None
        for _ in range(2):
            text = self.generate(system, contents, schema=schema, temperature=temperature, max_tokens=max_tokens,
                                 timeout=timeout)
            try:
                return parse_json_text(text)
            except ValueError as e:
                last = e
        raise GeminiError("bad_response", str(last))

    @staticmethod
    def _extract_text(data):
        fb = data.get("promptFeedback") or {}
        if fb.get("blockReason"):
            raise GeminiError("blocked", fb.get("blockReason"))
        cands = data.get("candidates") or []
        if not cands:
            raise GeminiError("bad_response", "no candidates")
        cand = cands[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        reason = cand.get("finishReason", "")
        if not text.strip():
            if reason in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"):
                raise GeminiError("blocked", reason)
            raise GeminiError("bad_response", f"empty ({reason})")
        return text


def parse_json_text(text):
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except ValueError:
        start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
        end = max(text.rfind("}"), text.rfind("]"))
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise
