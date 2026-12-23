"""Mise à jour intégrée : compare la version installée à celle du dépôt GitHub public, puis la remplace.

- seules deux adresses GitHub fixes sont contactées, en HTTPS et sans suivre de redirection ;
- aucune donnée de l'utilisateur n'est envoyée ; rien n'est installé sans un clic ;
- la nouvelle version est vérifiée (contenu, démarrage) avant de remplacer l'ancienne,
  qui est rétablie si le remplacement échoue. Les données (autre dossier) ne sont jamais touchées.
"""
import io
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile

from .config import ROOT_DIR, VERSION

log = logging.getLogger("englishlearning")

REPO = "g6109403-ops/EnglishCoach"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/main/app/config.py"
ZIP_URL = f"https://codeload.github.com/{REPO}/zip/refs/heads/main"
# Même liste que $Items dans tools/install.ps1 (vérifié par les tests).
ITEMS = ("app", "web", "tools", "EnglishCoach.pyw", "Installer.bat", "Desinstaller.bat", "README.md")
WORK_DIR = ".update"
MAX_ZIP = 20 * 1024 * 1024
MAX_UNPACKED = 100 * 1024 * 1024
CHECK_EVERY = 6 * 3600


class UpdateError(Exception):
    """Message destiné à l'utilisateur."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def parse_version(text):
    if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", text or ""):
        raise ValueError("version invalide")
    return tuple(int(x) for x in text.split("."))


def version_in(source):
    m = re.search(r'^VERSION = "([^"]+)"', source, re.M)
    if not m:
        raise ValueError("version introuvable")
    parse_version(m.group(1))
    return m.group(1)


def _move(src, dst):
    for attempt in range(6):  # un antivirus peut verrouiller brièvement un fichier
        try:
            return os.rename(src, dst)
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.3)


class Updater:
    def __init__(self, root=ROOT_DIR, current=VERSION, base_url=None):
        self.root = root
        self.current = current
        self.version_url = base_url + "/config.py" if base_url else VERSION_URL  # base_url : tests uniquement
        self.zip_url = base_url + "/main.zip" if base_url else ZIP_URL
        self.work = os.path.join(root, WORK_DIR)
        self._lock = threading.Lock()
        self._opener = urllib.request.build_opener(_NoRedirect)
        self._cache = None
        self._checked = 0.0

    def is_git_clone(self):
        return os.path.exists(os.path.join(self.root, ".git"))

    def _download(self, url, limit, timeout):
        req = urllib.request.Request(url, headers={"User-Agent": "EnglishCoach", "Cache-Control": "no-cache"})
        with self._opener.open(req, timeout=timeout) as r:
            data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError("fichier trop volumineux")
        return data

    def check(self, force=False):
        """Ne lève jamais d'erreur : sans Internet, l'application fonctionne normalement."""
        if self._cache and not force and time.time() - self._checked < CHECK_EVERY:
            return self._cache
        res = {"current": self.current, "latest": None, "available": False, "installable": not self.is_git_clone(),
               "error": None}
        try:
            res["latest"] = version_in(self._download(self.version_url, 200_000, 8).decode("utf-8"))
            res["available"] = parse_version(res["latest"]) > parse_version(self.current)
        except (OSError, ValueError) as e:
            log.info("Recherche de mise à jour impossible : %s", type(e).__name__)
            res["error"] = "Impossible de vérifier les mises à jour. Vérifiez votre connexion Internet."
            return res  # non mémorisé : nouvel essai à la prochaine demande
        self._cache, self._checked = res, time.time()
        return res

    def apply(self):
        """Télécharge, vérifie et installe la dernière version. Renvoie son numéro."""
        if self.is_git_clone():
            raise UpdateError("Cette copie est un dépôt Git : utilisez « git pull ».")
        if not self._lock.acquire(blocking=False):
            raise UpdateError("Une mise à jour est déjà en cours.")
        try:
            new = os.path.join(self.work, "new")
            try:
                self.clean()
                os.makedirs(new)
                version = self._unpack(self._download(self.zip_url, MAX_ZIP, 60), new)
            except (OSError, ValueError, zipfile.BadZipFile) as e:
                log.warning("Mise à jour : téléchargement refusé (%s)", type(e).__name__)
                raise UpdateError("Le téléchargement de la mise à jour a échoué. Réessayez plus tard.") from e
            if parse_version(version) <= parse_version(self.current):
                raise UpdateError("Vous avez déjà la dernière version.")
            self._smoke_test(new)
            self._swap(new)
            log.info("Mise à jour installée : %s -> %s", self.current, version)
            return version
        finally:
            self.clean()
            self._lock.release()

    def clean(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def _unpack(self, data, dest):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if sum(i.file_size for i in infos) > MAX_UNPACKED:
                raise ValueError("archive trop volumineuse")
            for i in infos:
                parts = i.filename.split("/")[1:]  # sans le dossier racine « EnglishCoach-main »
                if i.is_dir() or not parts or parts[0] not in ITEMS:
                    continue
                if any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts):
                    raise ValueError("chemin invalide")
                target = os.path.join(dest, *parts)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "wb") as f:
                    f.write(z.read(i))
        if not all(os.path.exists(os.path.join(dest, i)) for i in ITEMS):
            raise ValueError("archive incomplète")
        with open(os.path.join(dest, "app", "config.py"), encoding="utf-8") as f:
            return version_in(f.read())

    def _smoke_test(self, new):
        """La nouvelle version doit au moins se charger avec le Python de ce PC."""
        try:
            r = subprocess.run([sys.executable, "-B", "-c", "import app.main, app.core, app.server"], cwd=new, timeout=60,
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as e:
            raise UpdateError("La nouvelle version n'a pas pu être vérifiée : rien n'a été modifié.") from e
        if r.returncode:
            log.error("Mise à jour : la nouvelle version ne démarre pas\n%s", r.stderr.decode("utf-8", "replace")[-1500:])
            raise UpdateError("La nouvelle version ne démarre pas sur ce PC : rien n'a été modifié.")

    def _swap(self, new):
        old = os.path.join(self.work, "old")
        done = []  # déplacements effectués, à annuler dans l'ordre inverse en cas d'échec
        try:
            os.makedirs(old)
            for item in ITEMS:
                live = os.path.join(self.root, item)
                for src, dst in ((live, os.path.join(old, item)), (os.path.join(new, item), live)):
                    if os.path.exists(src):
                        _move(src, dst)
                        done.append((src, dst))
        except OSError as e:
            log.error("Mise à jour : remplacement impossible (%s), retour à la version précédente", type(e).__name__)
            for src, dst in reversed(done):
                _move(dst, src)
            raise UpdateError("Les fichiers n'ont pas pu être remplacés : l'ancienne version a été conservée.") from e
