"""Consignes (prompts) et schémas JSON envoyés à Gemini.

Toute la qualité pédagogique de l'IA dépend de ce fichier : les consignes sont rédigées
en anglais (meilleure obéissance du modèle) mais imposent des explications en français.
"""

LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]

LEVEL_GUIDANCE = {
    "A1": "very short simple sentences, present tense mostly, the 500 most common words, no idioms",
    "A2": "short simple sentences, common past and future forms, everyday vocabulary, no rare idioms",
    "B1": "clear standard English, varied tenses, a few common phrasal verbs, explain rare words in context",
    "B2": "natural English with varied structures, linking words, some idioms and phrasal verbs",
    "C1": "rich, idiomatic and nuanced English, complex structures, precise vocabulary",
    "C2": "fully native-like, sophisticated English with subtle idioms, humour and register shifts",
}

PERSONAS = {
    "kind": {
        "name": "Emma",
        "label": "Professeure bienveillante",
        "desc": "a warm, patient and encouraging English teacher. You praise real progress sincerely, "
                "reassure the learner, simplify when they struggle and make them feel confident speaking.",
    },
    "native": {
        "name": "Jack",
        "label": "Anglophone naturel",
        "desc": "a friendly native English speaker from Manchester who is NOT a teacher. You chat casually "
                "like a real friend: curious, relaxed, you share your own opinions, small anecdotes and "
                "everyday expressions. You never sound like a textbook.",
    },
    "strict": {
        "name": "Professor Grant",
        "label": "Professeur exigeant",
        "desc": "a demanding but fair teacher whose goal is fast progress. You challenge vague or too simple "
                "answers, ask the learner to develop, justify or rephrase, and deliberately ask questions that "
                "force them to use richer structures (conditionals, present perfect, passive, linking words). "
                "You are precise and do not give empty praise.",
    },
}

MODES = {
    "natural": (
        "NATURAL CONVERSATION MODE. In 'reply', do NOT mention, point out or correct the learner's mistakes "
        "(they are analysed silently and reviewed at the end of the session). React to WHAT they say, like a "
        "real conversation partner. Only if a mistake makes the message impossible to understand, ask what "
        "they meant."
    ),
    "teacher": (
        "TEACHER MODE. Your corrections are displayed to the learner right next to their message. In 'reply', "
        "start with ONE short sentence about the most important mistake if there is one (in simple English, "
        "e.g. 'Quick tip: we say \"I went\", not \"I goed\".'), then continue the conversation naturally. "
        "Do not repeat every correction in the reply. When the learner's message is correct, you may "
        "briefly acknowledge it."
    ),
}

FORMATS = {
    "gap": ("Phrase à trous", "a sentence with ONE gap shown as ____ (the base verb or a hint in brackets "
            "after the gap when useful); answer = only the missing word(s)"),
    "mcq": ("QCM", "a sentence with a gap ____ or a question, with 3 or 4 options; exactly one option is correct; "
            "answer = the exact text of the correct option"),
    "translate_fr_en": ("Traduction FR → EN", "prompt = a natural French sentence to translate into English; "
                        "answer = the best English translation"),
    "translate_en_fr": ("Traduction EN → FR", "prompt = an English sentence using the grammar point to translate "
                        "into French; answer = a natural French translation"),
    "conjugate": ("Conjugaison", "prompt = subject + verb in brackets + the tense/form required, e.g. "
                  "'she / (to write) / present perfect, negative'; answer = the full conjugated form with the "
                  "subject, e.g. 'she has not written'"),
    "correct": ("Correction de phrase", "prompt = an English sentence containing exactly ONE typical mistake "
                "related to the grammar point; answer = the full corrected sentence"),
    "build": ("Construction de phrase", "prompt = scrambled words separated by ' / ' that form exactly one "
              "correct sentence; answer = the full sentence"),
    "rephrase": ("Reformulation", "prompt = a sentence to transform following the instruction (e.g. active to "
                 "passive, direct to reported speech, two sentences joined with a conditional); answer = the full "
                 "transformed sentence"),
}

OPEN_FORMATS = {"translate_fr_en", "translate_en_fr", "correct", "build", "rephrase", "conjugate"}

# ------------------------------------------------------------------ schémas
S, A, O, B = "STRING", "ARRAY", "OBJECT", "BOOLEAN"


def _obj(props, required=None):
    return {"type": O, "properties": props, "required": required or list(props.keys()),
            "propertyOrdering": list(props.keys())}


def _arr(items):
    return {"type": A, "items": items}


_LEVEL_ENUM = {"type": S, "enum": LEVELS}

CHAT_SCHEMA = _obj({
    "reply": {"type": S},
    "corrections": _arr(_obj({
        "original": {"type": S},
        "corrected": {"type": S},
        "category": {"type": S, "enum": ["grammar", "tense", "vocabulary", "spelling", "word_order",
                                         "preposition", "article", "other"]},
        "explanation_fr": {"type": S},
        "example": {"type": S},
    })),
    "better_version": {"type": S},
    "level_estimate": _LEVEL_ENUM,
})

RECAP_SCHEMA = _obj({
    "summary_fr": {"type": S},
    "strengths_fr": _arr({"type": S}),
    "recurring_errors": _arr(_obj({
        "pattern_fr": {"type": S},
        "explanation_fr": {"type": S},
        "examples": _arr({"type": S}),
    })),
    "vocabulary": _arr(_obj({"word": {"type": S}, "translation": {"type": S}, "example": {"type": S}})),
    "advice_fr": {"type": S},
    "level_estimate": _LEVEL_ENUM,
})

HINT_SCHEMA = _obj({"suggestions": _arr(_obj({"en": {"type": S}, "fr": {"type": S}}))})

TRANSLATE_SCHEMA = _obj({"translation": {"type": S}, "notes_fr": {"type": S}})

EXERCISES_SCHEMA = _obj({"exercises": _arr(_obj({
    "format": {"type": S, "enum": list(FORMATS.keys())},
    "instruction": {"type": S},
    "prompt": {"type": S},
    "options": _arr({"type": S}),
    "answer": {"type": S},
    "accepted_answers": _arr({"type": S}),
    "explanation_fr": {"type": S},
    "extra_example": {"type": S},
}))})

EVAL_SCHEMA = _obj({
    "correct": {"type": B},
    "feedback_fr": {"type": S},
    "corrected_answer": {"type": S},
})

BATCH_EVAL_SCHEMA = _obj({"results": _arr(_obj({
    "index": {"type": "INTEGER"},
    "correct": {"type": B},
    "feedback_fr": {"type": S},
}))})

WORD_SCHEMA = _obj({
    "word": {"type": S},
    "ipa": {"type": S},
    "pos": {"type": S},
    "translation": {"type": S},
    "example": {"type": S},
    "example_fr": {"type": S},
    "synonyms": _arr({"type": S}),
    "collocations": _arr({"type": S}),
    "level": _LEVEL_ENUM,
})

WORDS_SCHEMA = _obj({"words": _arr(WORD_SCHEMA)})

_QUESTION = _obj({
    "type": {"type": S, "enum": ["mcq", "true_false", "open"]},
    "skill": {"type": S, "enum": ["comprehension", "vocabulary"]},
    "question": {"type": S},
    "options": _arr({"type": S}),
    "answer": {"type": S},
    "explanation_fr": {"type": S},
})

READING_SCHEMA = _obj({
    "title": {"type": S},
    "text": {"type": S},
    "summary_fr": {"type": S},
    "glossary": _arr(_obj({"word": {"type": S}, "meaning_fr": {"type": S}, "note": {"type": S}})),
    "questions": _arr(_QUESTION),
})

DIALOGUE_SCHEMA = _obj({
    "title": {"type": S},
    "context_fr": {"type": S},
    "speakers": _arr(_obj({"name": {"type": S}, "gender": {"type": S, "enum": ["female", "male"]}})),
    "lines": _arr(_obj({"speaker": {"type": S}, "text": {"type": S}})),
    "glossary": _arr(_obj({"word": {"type": S}, "meaning_fr": {"type": S}, "note": {"type": S}})),
    "questions": _arr(_QUESTION),
})

SENTENCES_SCHEMA = _obj({"sentences": _arr(_obj({"en": {"type": S}, "fr": {"type": S}, "focus": {"type": S}}))})


# ------------------------------------------------------------------ prompts
def chat_system(level, persona_key, mode, topic, weak_points=None, summary=""):
    p = PERSONAS.get(persona_key, PERSONAS["kind"])
    lines = [
        f"You are {p['name']}, {p['desc']}",
        f"You are chatting in English (written chat) with a French-speaking learner whose current CEFR level is {level}.",
        "",
        "CONVERSATION RULES",
        f"- Conversation topic: {topic}. Keep the conversation going around this topic (small natural digressions are fine). "
        "Remember everything said earlier (names, facts, opinions, plans the learner shared) and refer back to it naturally.",
        "- End your reply with exactly ONE open question or prompt that invites the learner to say more, "
        "unless the learner clearly wants to end the conversation.",
        f"- Adapt your English to level {level}: {LEVEL_GUIDANCE.get(level, LEVEL_GUIDANCE['B1'])}.",
        "- Progressive difficulty: if the learner handles your messages easily (long, accurate answers), gradually use "
        "richer vocabulary and structures; if they struggle, write in French or make many mistakes, simplify.",
        "- Keep replies short like a real chat: " + ("1 to 3 short sentences." if level in ("A1", "A2") else "2 to 5 sentences."),
        "- If the learner writes in French (or mixes in French words), understand it, answer in English and give them "
        "the English way to say what they meant.",
        "- Never switch to French in 'reply' except for a single word gloss in brackets when absolutely necessary at A1-A2.",
        "",
        "ERROR ANALYSIS (always, whatever the mode)",
        "- Analyse ONLY the learner's latest message. Put every real mistake in 'corrections': grammar, tense/conjugation, "
        "vocabulary/word choice, spelling, word order, prepositions, articles, French-like constructions (calques).",
        "- Do NOT flag: correct sentences, a missing final full stop, missing capital letters, informal chat style, "
        "or simple preferences. If the message has no real mistake, 'corrections' must be an empty list.",
        "- 'original' = the exact wrong fragment copied from the learner's message; 'corrected' = the corrected fragment; "
        "'explanation_fr' = a short, clear explanation IN FRENCH of the rule (why it is wrong); 'example' = one extra correct "
        "English sentence using the same rule.",
        "- explanation_fr must be written in natural, correct French and be linguistically accurate: name the rule "
        "(e.g. « agree est un verbe : on dit I agree, pas I am agree (calque de « je suis d'accord ») »). Never invent "
        "French words or wrong literal translations; if unsure, state the English rule simply.",
        "- 'better_version' = how a native speaker would naturally say the learner's whole message (same meaning), or an "
        "empty string if it was already natural.",
        "- 'level_estimate' = the CEFR level shown by the learner's latest message (vocabulary range, grammar, accuracy).",
        "",
        MODES.get(mode, MODES["natural"]),
    ]
    if weak_points:
        lines += ["", "The learner's known weak points (create natural opportunities to practise them, without saying so): "
                  + ", ".join(weak_points) + "."]
    if summary:
        lines += ["", "Summary of the earlier part of this conversation (keep it in mind):", summary]
    return "\n".join(lines)


CHAT_OPENER = ("(The learner has just opened the chat. There is no learner message to analyse: return an empty "
               "'corrections' list, an empty 'better_version' and your best guess for 'level_estimate'. Greet them in one "
               "short sentence, introduce yourself by your first name and start the conversation about the topic with an "
               "engaging, easy-to-answer question.)")


def recap_prompt(level, transcript, corrections):
    return (
        f"Here is an English conversation between a French-speaking learner (level {level}) and their tutor.\n\n"
        f"TRANSCRIPT:\n{transcript}\n\n"
        f"MISTAKES DETECTED DURING THE CONVERSATION (JSON):\n{corrections}\n\n"
        "Write an end-of-session review for the learner:\n"
        "- summary_fr: 2-3 sentences in French on how the conversation went (fluency, accuracy, range).\n"
        "- strengths_fr: 1 to 3 real strengths, in French.\n"
        "- recurring_errors: group the mistakes into patterns (max 5), most important first; pattern_fr names the rule in "
        "French, explanation_fr explains it simply, examples = 1-3 'wrong → right' pairs taken from the learner's mistakes.\n"
        "- vocabulary: 3 to 8 useful words or expressions from the conversation (or that would have helped), with French "
        "translation and an English example.\n"
        "- advice_fr: one concrete piece of advice in French for the next session.\n"
        "- level_estimate: CEFR level shown during this conversation.\n"
        "Be honest and precise; do not invent mistakes that are not in the list."
    )


def exercises_prompt(topic_title, topic_scope, level, formats, count, avoid):
    fmt_lines = "\n".join(f"- {f}: {FORMATS[f][1]}" for f in formats)
    avoid_txt = ""
    if avoid:
        avoid_txt = "\nDo NOT reuse these sentences already seen by the learner:\n" + "\n".join(f"* {a}" for a in avoid[:40])
    return (
        f"Create {count} English grammar exercises for a French-speaking learner of CEFR level {level}.\n"
        f"Grammar point: {topic_title}. Scope: {topic_scope}\n"
        f"Use these formats, spread as evenly as possible:\n{fmt_lines}\n\n"
        "QUALITY RULES\n"
        "- Every exercise must genuinely test this grammar point; vary subjects, contexts, vocabulary, affirmative/negative/"
        "question forms; no two exercises alike. Realistic, natural sentences; vocabulary suited to the level.\n"
        "- 'instruction' is written in French and says exactly what to do (e.g. 'Complétez avec le verbe au present perfect.').\n"
        "- 'prompt' holds only the content to work on (sentence with ____, French sentence, wrong sentence, scrambled words...).\n"
        "- 'answer' is the single best correct answer; 'accepted_answers' lists EVERY other answer that is also fully correct "
        "(contracted/full forms, alternative correct word orders or tenses when the context really allows them, synonyms "
        "in translations). Use an empty list if there are none. 'options' is an empty list except for mcq.\n"
        "- mcq: 3 or 4 options, exactly one correct, 'answer' identical to that option; distractors must reflect typical "
        "mistakes of French speakers.\n"
        "- Gap-fills must be unambiguous: add time markers or context so that only the expected form is correct.\n"
        "- 'explanation_fr': in French, explain the rule applied in THIS item and why the typical wrong answer is wrong "
        "(2-4 sentences).\n"
        "- 'extra_example': one more English example of the same rule followed by its French translation in brackets.\n"
        "- Double-check that every answer is 100% correct before answering."
        + avoid_txt
    )


def eval_prompt(item, user_answer):
    fmt = item.get("format", "")
    refs = [item.get("answer", "")] + list(item.get("accepted_answers") or [])
    target_lang = "French" if fmt == "translate_en_fr" else "English"
    return (
        "You are grading one exercise answered by a French-speaking learner of English.\n"
        f"Exercise type: {FORMATS.get(fmt, (fmt,))[0]}\n"
        f"Instruction (French): {item.get('instruction', '')}\n"
        f"Exercise: {item.get('prompt', '')}\n"
        f"Reference answer(s): {' | '.join(r for r in refs if r)}\n"
        f"Learner's answer: \"{user_answer}\"\n\n"
        f"Decide whether the learner's answer is CORRECT. The answer is in {target_lang}. Accept ANY answer that is "
        "grammatically correct, natural, keeps the meaning and fully performs the task (it must use the grammar "
        "structure targeted by the instruction when the instruction requires it), even if it differs from the reference. "
        "Ignore capital letters, final punctuation and contracted vs full forms. A single small typo that does not form "
        "another word or change the grammar may be accepted, but mention it. Wrong tense, wrong form, missing words, "
        "wrong meaning or ungrammatical answers are incorrect.\n"
        "feedback_fr: 1 to 3 sentences in French; if incorrect, point to the exact error and the rule; if correct but "
        "different from the reference, say so briefly. corrected_answer: the learner's answer minimally corrected "
        "(or identical if correct)."
    )


def reading_eval_prompt(text, items):
    lines = [f"Reading text:\n{text}\n", "Grade the learner's answers to these open questions. Accept any answer that is "
             "correct according to the text, even if worded differently or slightly imperfect in English; judge "
             "comprehension first, but mention big language mistakes in the feedback. Feedback in French, 1-2 sentences."]
    for i, it in enumerate(items):
        lines.append(f"\n[{i}] Question: {it['question']}\nExpected: {it['answer']}\nLearner: {it['user_answer']}")
    return "\n".join(lines)


READING_LENGTH = {"A1": 120, "A2": 180, "B1": 280, "B2": 380, "C1": 480, "C2": 560}
TEXT_TYPES = {
    "article": "a magazine article",
    "story": "a short story with a clear plot",
    "dialogue": "a dialogue between two or three people (format each line as 'Name: ...')",
    "science": "a popular-science text",
    "news": "a fictional but realistic news report (clearly invented events, no real people)",
    "documentary": "a documentary-style informative text",
    "email": "an email or a letter",
}


def reading_prompt(level, text_type, topic, avoid_titles):
    words = READING_LENGTH.get(level, 280)
    avoid = ("\nAvoid these titles/subjects already read: " + "; ".join(avoid_titles[:20])) if avoid_titles else ""
    return (
        f"Write {TEXT_TYPES.get(text_type, 'a text')} in English for a French-speaking learner of CEFR level {level}, "
        f"about: {topic or 'a subject of your choice that is interesting for an adult'}. Length: about {words} words. "
        f"Vocabulary and grammar strictly adapted to {level} ({LEVEL_GUIDANCE.get(level)}). Use paragraphs separated by a "
        "blank line. Give it an engaging title.\n"
        "Then provide:\n"
        "- summary_fr: a 2-sentence summary in French (shown only after the answers).\n"
        "- glossary: 5 to 10 important or difficult words/expressions that appear EXACTLY as written in the text, with "
        "their meaning in French in this context and an optional short note (register, false friend...).\n"
        "- questions: 7 questions in English: 4 or 5 comprehension questions (mix of mcq, true_false and 1-2 open) and 2 or "
        "3 vocabulary-in-context questions (skill='vocabulary', e.g. 'What does X mean in paragraph 2?'). For mcq give 4 "
        "options and answer = exact text of the right option; for true_false options = ['True', 'False'] and answer is one "
        "of them; for open questions options = [] and answer = a model answer. explanation_fr: in French, why this is the "
        "answer, quoting the relevant part of the text."
        + avoid
    )


def dialogue_prompt(level, situation):
    return (
        f"Write a realistic spoken English dialogue for listening practice, CEFR level {level}, situation: "
        f"{situation or 'an everyday situation of your choice'}. 2 speakers (one female, one male), 8 to 14 lines, "
        f"natural spoken English adapted to {level} ({LEVEL_GUIDANCE.get(level)}). Each line's 'speaker' must be exactly one "
        "of the speakers' names. context_fr: one sentence in French describing the situation (without giving away the "
        "answers). glossary: 3 to 6 useful expressions from the dialogue with French meaning. questions: 5 listening "
        "comprehension questions in English (mcq with 3-4 options or true_false; answer = exact option text; "
        "skill='comprehension'), explanation_fr in French quoting the relevant line."
    )


def words_prompt(category_label, level, count, known):
    known_txt = ("\nThe learner already knows these words, do NOT include them: " + ", ".join(known[:250])) if known else ""
    return (
        f"Give {count} useful English words or expressions in the category '{category_label}' for a French-speaking learner "
        f"of CEFR level {level} (slightly challenging but useful, high frequency in real life first).\n"
        "For each: word (lemma, or the expression), ipa (British or American IPA between slashes), pos (part of speech in "
        "French: nom, verbe, adjectif, expression...), translation (French, most common meanings separated by commas), "
        "example (a natural English sentence), example_fr (its French translation), synonyms (0-3), collocations (1-3 "
        "frequent combinations), level (CEFR)." + known_txt
    )


def enrich_prompt(word, hint_translation=""):
    hint = f" The learner thinks it means '{hint_translation}' in French." if hint_translation else ""
    return (
        f"Give the dictionary entry for the English word or expression '{word}' for a French-speaking learner.{hint} "
        "If the spelling is wrong, use the correct spelling in 'word'. Fields: word, ipa (between slashes), pos (in French), "
        "translation (French, main meanings), example, example_fr, synonyms (0-3), collocations (1-3), level (CEFR)."
    )


def sentences_prompt(level, count, purpose):
    if purpose == "pronunciation":
        what = ("sentences for pronunciation practice: include sounds that are hard for French speakers (th, h, short/long "
                "i, w, -ed endings, word stress); 'focus' names the difficulty in French")
    else:
        what = "sentences for a dictation exercise, natural and useful; 'focus' names a spelling/listening trap in French"
    return (f"Give {count} English {what}. CEFR level {level} ({LEVEL_GUIDANCE.get(level)}). Each sentence 5-16 words. "
            "fr = French translation.")


def hint_prompt(level, last_ai_message):
    return (f"The learner (level {level}) must answer this message in a conversation: \"{last_ai_message}\"\n"
            "Suggest 3 short, varied possible answers they could write (at their level, first person, natural), each with "
            "its French translation.")


def translate_prompt(text):
    return (f"Translate this English message into natural French: \"{text}\". In notes_fr, explain briefly (French) any "
            "idiom or tricky word (or empty string).")
