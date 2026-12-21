"""Répétition espacée (variante de SM-2 avec 4 boutons).

grade : 0 = À revoir, 1 = Difficile, 2 = Bien, 3 = Facile
- un mot raté revient dans 10 minutes et son facteur de facilité baisse ;
- un mot facile voit son intervalle grandir plus vite.
"""
from datetime import datetime, timedelta, timezone

MIN_EF = 1.3


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def schedule(card, grade, now=None):
    """card: dict(ef, interval, reps, lapses). Renvoie un nouveau dict avec due (ISO)."""
    now = now or now_utc()
    ef = float(card.get("ef") or 2.5)
    interval = float(card.get("interval") or 0)
    reps = int(card.get("reps") or 0)
    lapses = int(card.get("lapses") or 0)
    grade = max(0, min(3, int(grade)))

    if grade == 0:
        reps = 0
        lapses += 1
        ef = max(MIN_EF, ef - 0.2)
        interval = 0
        due = now + timedelta(minutes=10)
    else:
        if reps == 0:
            interval = {1: 1, 2: 1, 3: 4}[grade]
        elif reps == 1:
            interval = {1: 2, 2: 4, 3: 7}[grade]
        else:
            factor = {1: 1.2, 2: ef, 3: ef * 1.3}[grade]
            interval = max(interval + 1, round(interval * factor))
        ef = max(MIN_EF, ef + {1: -0.15, 2: 0.0, 3: 0.15}[grade])
        reps += 1
        interval = min(interval, 365)
        due = now + timedelta(days=interval)
    return {"ef": round(ef, 3), "interval": interval, "reps": reps, "lapses": lapses, "due": iso(due)}


def preview_intervals(card):
    """Texte court affiché sous chaque bouton (ex. '10 min', '4 j')."""
    out = {}
    for g in range(4):
        r = schedule(card, g)
        out[g] = "10 min" if g == 0 else (f"{int(r['interval'])} j" if r["interval"] < 31 else f"{round(r['interval'] / 30)} mois")
    return out
