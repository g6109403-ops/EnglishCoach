"""Lanceur sans console (double-clic ou raccourci Windows : pythonw.exe EnglishCoach.pyw)."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if sys.stdout is None:  # pythonw : pas de console
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = None

from app.main import main  # noqa: E402

if __name__ == "__main__":
    main(sys.argv[1:])
