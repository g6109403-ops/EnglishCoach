"""Évaluation locale des réponses (sans IA) : normalisation tolérante et comparaison.

Renvoie True / False quand la réponse peut être jugée localement, None quand seule
l'IA peut trancher (formulation différente d'une réponse ouverte).
"""
import re
import unicodedata

_APOS = str.maketrans({"’": "'", "‘": "'", "`": "'", "´": "'", "“": '"', "”": '"', "\u00a0": " "})

_CONTRACTIONS = [
    (r"\bwon't\b", "will not"), (r"\bshan't\b", "shall not"), (r"\bcan't\b", "cannot"),
    (r"\bcan not\b", "cannot"), (r"\bain't\b", "am not"), (r"\blet's\b", "let us"),
    (r"n't\b", " not"), (r"'m\b", " am"), (r"'re\b", " are"), (r"'ve\b", " have"), (r"'ll\b", " will"),
    (r"\bgonna\b", "going to"), (r"\bwanna\b", "want to"),
]


def _strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def basic_norm(s):
    s = (s or "").translate(_APOS).lower().strip()
    s = re.sub(r"[.,!?;:\"()\[\]{}«»…]+", " ", s)
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def variants(s, lang="en"):
    """Ensemble de formes normalisées équivalentes (contractions développées, 'd/'s ambigus)."""
    base = basic_norm(s)
    if lang == "fr":
        return {base, _strip_accents(base)}
    for pat, rep in _CONTRACTIONS:
        base = re.sub(pat, rep, base)
    base = re.sub(r"\s+", " ", base).strip()
    out = {base}
    # 'd -> had / would ; 's -> is / has (ou possessif : on garde aussi la forme brute)
    todo = [base]
    for token, reps in (("'d", ("had", "would")), ("'s", ("is", "has"))):
        new = []
        for v in todo:
            if re.search(r"\w" + token + r"\b", v):
                for r in reps:
                    new.append(re.sub(r"(\w)" + token + r"\b", r"\1 " + r, v))
            new.append(v)
        todo = new
    out.update(todo)
    return out


def matches(user, refs, lang="en"):
    u = variants(user, lang)
    if not any(x for x in u):
        return False
    for r in refs:
        if r and u & variants(r, lang):
            return True
    return False


def check_local(item, user_answer):
    """item: dict avec format, answer, accepted_answers, options."""
    fmt = item.get("format", "gap")
    refs = [item.get("answer", "")] + list(item.get("accepted_answers") or [])
    lang = "fr" if fmt == "translate_en_fr" else "en"
    if not (user_answer or "").strip():
        return False
    if fmt in ("mcq", "true_false"):
        return basic_norm(user_answer) == basic_norm(item.get("answer", ""))
    if matches(user_answer, refs, lang):
        return True
    if fmt in ("gap",):
        # Réponse à trous : l'apprenant a peut-être recopié toute la phrase.
        prompt = item.get("prompt", "")
        if "____" in prompt:
            for r in refs:
                full = prompt.replace("____", r, 1)
                full = re.sub(r"\([^)]*\)", "", full)
                if matches(user_answer, [full], lang):
                    return True
        return False
    return None  # réponse ouverte différente : à faire juger par l'IA


def word_diff(expected, got):
    """Alignement mot à mot (LCS). Renvoie (score 0..1, [(mot, ok)])."""
    e = basic_norm(expected).split()
    g = basic_norm(got).split()
    n, m = len(e), len(g)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            dp[i][j] = dp[i + 1][j + 1] + 1 if e[i] == g[j] else max(dp[i + 1][j], dp[i][j + 1])
    i = j = 0
    marks = []
    while i < n:
        if j < m and e[i] == g[j]:
            marks.append((e[i], True)); i += 1; j += 1
        elif j < m and dp[i][j + 1] >= dp[i + 1][j]:
            j += 1
        else:
            marks.append((e[i], False)); i += 1
    score = (sum(1 for _, ok in marks if ok) / n) if n else 0.0
    return score, marks
