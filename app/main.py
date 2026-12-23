"""Point d'entrée : démarre le serveur local et ouvre l'interface dans une fenêtre d'application.

Usage : python -m app.main [--no-browser] [--port 47821] [--data-dir DIR] [--no-idle-exit]
"""
import argparse
import json
import logging
import logging.handlers
import os
import shutil
import socket
import subprocess
import sys
import threading
import urllib.request

sys.dont_write_bytecode = True

from .config import APP_NAME, DEFAULT_PORT, ROOT_DIR, data_dir  # noqa: E402


def _setup_logging(directory):
    handler = logging.handlers.RotatingFileHandler(os.path.join(directory, "app.log"), maxBytes=300_000,
                                                   backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger("englishlearning")
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if sys.stderr is not None:
        root.addHandler(logging.StreamHandler())
    return root


def _running_instance(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            return json.loads(r.read().decode("utf-8")).get("app") == APP_NAME
    except Exception:
        return False


def _port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _find_browser():
    candidates = []
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            candidates.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for c in candidates:
        if os.path.isfile(c):
            return c
    for name in ("msedge", "microsoft-edge", "google-chrome", "chromium", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


def open_window(url):
    browser = _find_browser()
    if browser:
        try:
            flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
            subprocess.Popen([browser, f"--app={url}", "--window-size=1280,860"], creationflags=flags,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            pass
    import webbrowser
    webbrowser.open(url)


def _relaunch(args, port):
    """Après une mise à jour : démarre la nouvelle version sur le même port (la fenêtre ouverte s'y reconnecte)."""
    cmd = [sys.executable, os.path.join(ROOT_DIR, "EnglishCoach.pyw"), "--no-browser", "--port", str(port)]
    for opt, value in (("--data-dir", args.data_dir), ("--gemini-url", args.gemini_url), ("--update-url", args.update_url)):
        if value:
            cmd += [opt, value]
    if args.no_idle_exit:
        cmd.append("--no-idle-exit")
    subprocess.Popen(cmd, cwd=ROOT_DIR, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(argv=None):
    ap = argparse.ArgumentParser(description="English Coach")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-idle-exit", action="store_true")
    ap.add_argument("--gemini-url", default=None, help=argparse.SUPPRESS)  # tests uniquement
    ap.add_argument("--update-url", default=None, help=argparse.SUPPRESS)  # tests uniquement
    args = ap.parse_args(argv)

    if args.data_dir:
        os.environ["ENGLISH_APP_DATA"] = args.data_dir
    ddir = data_dir()
    log = _setup_logging(ddir)

    from .config import Config
    cfg = Config(ddir)
    port = args.port or int(cfg.get("port") or DEFAULT_PORT)

    if _running_instance(port):
        if not args.no_browser:
            open_window(f"http://127.0.0.1:{port}/")
        return 0
    if not _port_free(port):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

    from .core import Coach
    from .server import make_server
    from .updater import Updater
    coach = Coach(ddir, gemini_base_url=args.gemini_url)
    server = make_server(coach, port, idle_timeout=None if args.no_idle_exit else 120,
                         updater=Updater(base_url=args.update_url))
    url = f"http://127.0.0.1:{server.port}/"
    log.info("English Coach démarré sur %s (données : %s)", url, ddir)
    if not args.no_idle_exit:
        threading.Thread(target=server.watchdog, daemon=True).start()
    if not args.no_browser:
        open_window(url)
    else:
        print(url, flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        coach.db.close()
        log.info("Arrêt.")
    if server.restart:
        _relaunch(args, server.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
