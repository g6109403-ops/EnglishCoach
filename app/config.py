"""Configuration locale : dossier de données, réglages et stockage sécurisé de la clé API.

La clé Gemini n'est jamais écrite dans le dossier du projet : elle est stockée dans
%LOCALAPPDATA%\\EnglishLearning\\config.json, chiffrée avec DPAPI (liée à la session Windows).
La variable d'environnement GEMINI_API_KEY est aussi acceptée (prioritaire).
"""
import base64
import json
import os
import sys
import threading

APP_NAME = "EnglishLearning"
APP_TITLE = "English Coach"
VERSION = "1.1.0"  # à augmenter à chaque publication : c'est ce qui déclenche la mise à jour intégrée
DEFAULT_PORT = 47821
DEFAULT_MODEL = "gemini-flash-latest"

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(ROOT_DIR, "web")
CONTENT_DIR = os.path.join(ROOT_DIR, "app", "content")


def data_dir():
    override = os.environ.get("ENGLISH_APP_DATA")
    if override:
        path = override
    else:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
        path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


# ---------------------------------------------------------------- DPAPI (Windows)
def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    flags = 0x01  # CRYPTPROTECT_UI_FORBIDDEN
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(blob_in), ctypes.c_wchar_p(APP_NAME), None, None, None,
                                      flags, ctypes.byref(blob_out))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, flags,
                                        ctypes.byref(blob_out))
    if not ok:
        raise OSError("DPAPI failure")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def protect_secret(secret):
    raw = secret.encode("utf-8")
    if sys.platform == "win32":
        try:
            return "dpapi:" + base64.b64encode(_dpapi(raw, True)).decode("ascii")
        except Exception:
            pass
    return "b64:" + base64.b64encode(raw).decode("ascii")


def unprotect_secret(stored):
    if not stored:
        return ""
    try:
        kind, payload = stored.split(":", 1)
        raw = base64.b64decode(payload)
        if kind == "dpapi":
            return _dpapi(raw, False).decode("utf-8")
        if kind == "b64":
            return raw.decode("utf-8")
    except Exception:
        return ""
    return ""


class Config:
    """Petit fichier JSON hors du dépôt de code (dans le dossier de données)."""

    def __init__(self, directory=None):
        self.dir = directory or data_dir()
        self.path = os.path.join(self.dir, "config.json")
        self._lock = threading.Lock()
        self._data = {}
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self._data = json.load(f)
        except (OSError, ValueError):
            self._data = {}
        # Clé saisie à la main en clair dans config.json -> chiffrée automatiquement.
        plain = self._data.pop("gemini_api_key", None)
        if plain and isinstance(plain, str) and plain.strip():
            self._data["api_key_protected"] = protect_secret(plain.strip())
            self.save()

    def save(self):
        with self._lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
            os.replace(tmp, self.path)

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value
        self.save()

    # -- clé API
    def api_key(self):
        env = os.environ.get("GEMINI_API_KEY", "").strip()
        if env:
            return env
        return unprotect_secret(self._data.get("api_key_protected", "")).strip()

    def api_key_source(self):
        if os.environ.get("GEMINI_API_KEY", "").strip():
            return "env"
        return "config" if self._data.get("api_key_protected") else "none"

    def set_api_key(self, key):
        key = (key or "").strip()
        if key:
            self._data["api_key_protected"] = protect_secret(key)
        else:
            self._data.pop("api_key_protected", None)
        self.save()

    def masked_key(self):
        key = self.api_key()
        if not key:
            return ""
        return key[:4] + "…" + key[-4:] if len(key) > 10 else "••••"

    def model(self):
        return self._data.get("model") or DEFAULT_MODEL
