"""Consignes et schémas Gemini de la rubrique « Mes cours » (apprendre à partir de ses propres leçons).

Principes imposés à Gemini :
- fidélité au document : rien n'est présenté comme « dans le cours » s'il n'y figure pas ; l'illisible est signalé ;
- les règles du cours sont TOUJOURS exigées ; le niveau CECRL ne règle que la langue des exercices
  (vocabulaire, longueur et complexité des phrases, situations, tournures) ;
- une réponse différente de la référence mais correcte est acceptée.
"""
import json

from .prompts import LEVEL_GUIDANCE, LEVELS, _arr, _obj

S, B, I = "STRING", "BOOLEAN", "INTEGER"


def _enum(values):
    return {"type": S, "enum": list(values)}


# Formats d'exercices : libellé affiché, consigne de rédaction pour Gemini.
LESSON_FORMATS = {
    "mcq": ("QCM", "a question or a sentence with a gap ____ and 3 or 4 options; exactly ONE option is correct; "
                   "answer = the exact text of the correct option; distractors = typical learner mistakes on the rule"),
    "gap": ("Phrase à trous", "a contextualised sentence with ONE gap ____ (a hint in brackets after the gap when needed); "
                              "answer = only the missing word(s)"),
    "conjugate": ("Conjugaison", "subject + verb in brackets + required form, e.g. 'she / (to watch) / present simple, "
                                 "negative'; answer = the full form with the subject"),
    "translate_fr_en": ("Traduction FR → EN", "prompt = a natural French sentence whose translation requires the rule; "
                                              "answer = the best English translation; accepted_answers = other correct "
                                              "translations"),
    "translate_en_fr": ("Traduction EN → FR", "prompt = an English sentence using the rule; answer = a natural French "
                                              "translation; accepted_answers = other correct translations"),
    "build": ("Construction de phrase", "prompt = scrambled words separated by ' / ' forming exactly one correct "
                                        "sentence, OR a French instruction such as 'Write a sentence about X using Y'; "
                                        "answer = a model sentence"),
    "correct": ("Correction d'erreur", "prompt = an English sentence containing exactly ONE typical mistake on the "
                                       "rule; answer = the full corrected sentence"),
    "open": ("Question ouverte", "a short question about the rule or asking for an explanation/example in the "
                                 "learner's words (French allowed for explanations); answer = a model answer"),
    "situation": ("Mise en situation", "a realistic situation described in 1-2 sentences, asking the learner to "
                                       "write 1-2 English sentences that require the rule; answer = a model answer"),
    "rephrase": ("Reformulation", "a sentence to transform following a precise instruction (e.g. rewrite with the "
                                  "possessive case); answer = the full transformed sentence"),
    "combined": ("Exercice de synthèse", "a task combining SEVERAL rules of the lesson (e.g. 2-3 linked gaps "
                                         "separated by commas, or one sentence to write using two rules); answer = "
                                         "model answer; for several gaps, answers separated by ', '"),
}
CLOSED_FORMATS = {"mcq"}
LONG_FORMATS = {"open", "situation", "combined", "build"}
PRODUCTION_FORMATS = {"translate_fr_en", "build", "open", "situation", "combined", "rephrase"}
SKILLS = ["recognize", "know", "apply", "translate", "produce"]
STEP_KINDS = ["learn", "recognize", "practice", "translate", "correct", "produce", "mixed"]
EXPECT_SKILLS = ["know", "use", "recognize", "translate", "build", "exceptions"]

# ------------------------------------------------------------------ schémas
ANALYSIS_SCHEMA = _obj({
    "is_english_lesson": {"type": B},
    "title": {"type": S},
    "subject_fr": {"type": S},
    "summary_fr": {"type": S},
    "pages": _arr(_obj({"page": {"type": I}, "legibility": _enum(["good", "partial", "poor"]),
                        "content_fr": {"type": S}, "orientation_note_fr": {"type": S}})),
    "notions": _arr(_obj({
        "id": {"type": S}, "name": {"type": S}, "rule_fr": {"type": S},
        "forms": _arr({"type": S}), "examples": _arr({"type": S}), "exceptions": _arr({"type": S}),
        "source_pages": _arr({"type": I}), "from_handwriting": {"type": B},
    })),
    "tables": _arr(_obj({"title": {"type": S}, "headers": _arr({"type": S}),
                         "rows": _arr(_obj({"cells": _arr({"type": S})}))})),
    "vocabulary": _arr(_obj({"en": {"type": S}, "fr": {"type": S}})),
    "course_exercises": _arr({"type": S}),
    "teacher_notes": _arr({"type": S}),
    "expectations": _arr(_obj({"skill": _enum(EXPECT_SKILLS), "text_fr": {"type": S},
                               "basis": _enum(["explicit", "inferred"]), "evidence_fr": {"type": S}})),
    "expectations_clarity": _enum(["clear", "partial", "unclear"]),
    "expectations_note_fr": {"type": S},
    "unreadable": _arr(_obj({"page": {"type": I}, "location_fr": {"type": S}, "impact_fr": {"type": S}})),
    "additions": _arr(_obj({"text_fr": {"type": S}, "reason_fr": {"type": S}})),
})

PLAN_SCHEMA = _obj({
    "objective_fr": {"type": S},
    "warnings_fr": _arr({"type": S}),
    "steps": _arr(_obj({
        "title_fr": {"type": S}, "aim_fr": {"type": S}, "kind": _enum(STEP_KINDS),
        "notions": _arr({"type": S}), "formats": _arr(_enum(LESSON_FORMATS)),
        "difficulty": {"type": I}, "count": {"type": I},
    })),
})

STEP_SCHEMA = _obj({
    "intro_fr": {"type": S},
    "exercises": _arr(_obj({
        "format": _enum(LESSON_FORMATS), "instruction": {"type": S}, "prompt": {"type": S},
        "options": _arr({"type": S}), "answer": {"type": S}, "accepted_answers": _arr({"type": S}),
        "explanation_fr": {"type": S}, "extra_example": {"type": S}, "notion_id": {"type": S},
        "skill": _enum(SKILLS), "difficulty": {"type": I}, "grading_focus": {"type": S},
    })),
})

EVAL_SCHEMA = _obj({
    "correct": {"type": B},
    "error_type": _enum(["none", "unnatural", "spelling", "grammar", "meaning", "incomplete", "off_task"]),
    "confidence": _enum(["high", "medium", "low"]),
    "feedback_fr": {"type": S},
    "corrected_answer": {"type": S},
    "rework_fr": {"type": S},
})

# ------------------------------------------------------------------ consignes
SYSTEM_ANALYST = ("You are a meticulous English teacher who digitises a French-speaking student's English lesson "
                  "from photos. Faithfulness to the document is your absolute priority.")
SYSTEM_TEACHER = ("You are an expert English teacher and exam writer for French-speaking secondary and adult "
                  "learners. You build rigorous, progressive practice from the learner's OWN lesson.")
SYSTEM_GRADER = "You are a fair, precise and rigorous English teacher grading a learner's answer."


def analysis_prompt(page_numbers, base=None, reanalyse=False):
    pages = ", ".join(str(p) for p in page_numbers)
    head = (f"The images are photos or scans of an English lesson (pages {pages}, in this order; each image is "
            "preceded by its page label).\n")
    if base:
        mode = ("These page(s) are RE-SCANNED versions of pages already analysed: replace what came from them."
                if reanalyse else "These page(s) are NEW pages added to the lesson.")
        head += (f"{mode} Here is the CURRENT analysis of the lesson, already checked and possibly edited by the "
                 "learner. Return the COMPLETE updated analysis: keep the learner's edits and everything coming from "
                 "other pages unchanged, and integrate the content of these page(s).\n"
                 f"CURRENT ANALYSIS:\n{json.dumps(base, ensure_ascii=False)}\n\n")
    return head + (
        "Analyse the document and reconstruct it in a clear, structured way.\n"
        "STRICT FAITHFULNESS RULES:\n"
        "1. Report ONLY what is actually written on the pages. Never present a rule, example, exception or table "
        "as part of the lesson if it is not on the pages. If the lesson's explanation is incomplete, keep it "
        "incomplete; you may put useful missing information in 'additions' (clearly marked as NOT in the course).\n"
        "2. If a part is blurred, cut, hidden, too small or illegible, list it in 'unreadable' (page, where, what "
        "may be missing) and DO NOT guess its content. Set each page's 'legibility' honestly.\n"
        "3. Read rotated or upside-down pages anyway and mention it in 'orientation_note_fr' "
        "(leave 'orientation_note_fr' EMPTY when the page is upright).\n"
        "4. Handwritten notes: include them only if legible; flag notions coming from handwriting "
        "(from_handwriting) and copy teacher annotations (underlined items, 'à savoir', 'contrôle', arrows, "
        "remarks) into 'teacher_notes'.\n"
        "5. 'examples' and 'forms' are copied from the document (fix only obvious OCR slips). 'rule_fr' restates "
        "the rule of the document clearly in French, without adding new rules. Conjugation tables and other "
        "tables go to 'tables' (one row = list of cells).\n"
        "6. 'notions': one entry per distinct rule / point of the lesson, with short ids n1, n2, ... (keep existing "
        "ids when updating). 'source_pages' = page numbers.\n"
        "7. 'course_exercises': exercises present in the document (summarised, with their instructions).\n"
        "8. EXPECTATIONS: infer what the learner is expected to master for an assessment and distinguish it from "
        "what is merely presented. For each expectation give the skill (know = know the rule; use = use it "
        "correctly in sentences; recognize = identify the structure; translate; build = construct sentences; "
        "exceptions = know the exceptions), basis = 'explicit' only if the document says so (instructions such "
        "as 'à apprendre', exercises of the lesson, teacher annotations, 'contrôle'), otherwise 'inferred', and "
        "'evidence_fr' = what it is based on. If expectations are not clear from the document, set "
        "expectations_clarity to 'partial' or 'unclear' and explain in expectations_note_fr; never invent "
        "requirements.\n"
        "9. 'is_english_lesson' = false if the document is not an English-language lesson; then describe it "
        "briefly and keep other lists minimal.\n"
        "All explanations in French (correct, natural French). Title: the lesson's title or a short descriptive "
        "title in French."
    )


def lesson_text(lesson_analysis, goal=None):
    """Version texte compacte du cours validé (aucune image n'est renvoyée après l'analyse)."""
    a = lesson_analysis or {}
    keep = {k: a.get(k) for k in ("title", "subject_fr", "summary_fr", "notions", "tables", "vocabulary",
                                  "course_exercises", "teacher_notes", "expectations", "expectations_clarity",
                                  "expectations_note_fr") if a.get(k)}
    out = "LESSON (validated by the learner; this is the ONLY source of rules):\n" + json.dumps(keep, ensure_ascii=False)
    if goal:
        extra = {k: goal.get(k) for k in ("teacher_oral", "test_scope", "teacher_emphasis") if goal.get(k)}
        if extra:
            out += ("\n\nTEACHER'S EXPECTATIONS added by the learner (oral instructions, content of the next test, "
                    "points the teacher insisted on) — give them high priority:\n" + json.dumps(extra, ensure_ascii=False))
    return out


def _level_block(level):
    return (f"LANGUAGE LEVEL OF THE EXERCISES: {level} ({LEVEL_GUIDANCE.get(level, '')}).\n"
            "CRUCIAL: this CEFR level ONLY controls the language of the exercises: vocabulary, sentence length and "
            "complexity, contexts, situations and expressions. It NEVER relaxes the grammar rules of the lesson: "
            "what the lesson requires is always required and must be applied correctly, at any level.\n")


def plan_prompt(analysis, goal, budget):
    return (
        lesson_text(analysis, goal) + "\n\n"
        f"LEARNER'S GOAL: {goal.get('objective') or 'master this lesson'}\n"
        + _level_block(goal.get("level", "B1")) +
        f"Suggested total number of exercises for the steps (excluding the final test): about {budget}.\n\n"
        "Design a structured, progressive learning path of 3 to 6 steps for THIS lesson. The application adds the "
        "final evaluation itself: do not include it.\n"
        "Typical progression (adapt it, merge or skip steps): understand the rules -> recognise the structures -> "
        "apply them in sentences -> translate -> find and correct errors -> use them in real situations / free "
        "production. Adapt to the goal: 'just understand the rules' = more know/recognise; 'use correctly' or "
        "'exam' = more application and production; 'exceptions' = a dedicated step. Give priority to the "
        "teacher's expectations and the content announced for the test.\n"
        "For each step: title_fr, aim_fr (one sentence: what the learner will be able to do), kind, the notion ids "
        "it targets (only ids existing in the lesson), 1 to 4 formats chosen for their pedagogical relevance "
        "(never all of them), difficulty 1-3 increasing over the path, count 4-10.\n"
        "Available formats:\n" + "\n".join(f"- {k}: {v[1]}" for k, v in LESSON_FORMATS.items()) + "\n"
        "warnings_fr: concerns the learner must know (e.g. expectations unclear, lesson too short for the goal, "
        "unreadable parts that limit the path, document not an English lesson). Empty list if none. Never invent.\n"
        "objective_fr: the goal reformulated in one sentence in French."
    )


def step_prompt(analysis, goal, step, step_no, n_steps, mastery, avoid, final=False):
    notions = step.get("notions") or [n.get("id") for n in (analysis.get("notions") or [])]
    fmts = step.get("formats") or list(LESSON_FORMATS)
    lines = [lesson_text(analysis, goal), "",
             f"LEARNER'S GOAL: {goal.get('objective') or 'master this lesson'}",
             _level_block(goal.get("level", "B1"))]
    if final:
        lines.append(
            f"Create the FINAL EVALUATION of this lesson: {step['count']} exercises. It must check that the learner "
            "masters EVERY notion of the lesson (each notion at least once, the important ones twice), with a mix of "
            "skills: about 25% recognise/know (mcq, gap), 40% application (gap, conjugate, correct, translate_en_fr, "
            "rephrase), 35% production (translate_fr_en, build, situation, open, combined). Difficulty: about 30% "
            "level 1, 40% level 2, 30% level 3 (level 3 = no clue, longer context, combination of rules, "
            "exceptions). No hints that give the answer away. Reflect the teacher's expectations and the content "
            "announced for the test.")
    else:
        lines.append(
            f"STEP {step_no}/{n_steps}: {step.get('title_fr', '')} — aim: {step.get('aim_fr', '')} (kind: "
            f"{step.get('kind', 'practice')}).\nTarget notions: {', '.join(notions)}. Difficulty: "
            f"{step.get('difficulty', 2)} (1 = guided, 2 = standard, 3 = demanding). Create {step['count']} exercises.")
        if step.get("remedial"):
            lines.append("This is a REMEDIATION step: the learner made many mistakes on these notions. intro_fr must "
                         "re-explain the rule of the lesson simply and differently, with a new clear example, and "
                         "the exercises must start very guided and target the exact mistakes listed below.")
    lines.append("Use only these formats, chosen for their relevance: " + ", ".join(fmts) + ".")
    lines.append("Format specifications:\n" + "\n".join(f"- {k}: {v[1]}" for k, v in LESSON_FORMATS.items() if k in fmts))
    if mastery:
        lines.append("Learner's results so far per notion (0-1) and recent mistakes: " + json.dumps(mastery, ensure_ascii=False))
    if avoid:
        lines.append("Do NOT reuse these sentences already seen:\n" + "\n".join(f"* {a}" for a in avoid[:40]))
    lines.append(
        "REQUIREMENTS:\n"
        "- Every exercise practises a notion of THIS lesson (notion_id = its id) and follows the lesson's rules, "
        "forms, examples and exceptions. Do not test rules that are not in the lesson. Exceptions only if they are "
        "in the lesson.\n"
        "- Contextualised, realistic and varied sentences (school, family, travel, work, hobbies...), never the same "
        "sentence twice, never copied from the lesson's examples.\n"
        "- Order the exercises from easier to harder.\n"
        "- Closed formats (mcq, gap, conjugate) must have ONE unambiguous answer; put every other correct variant "
        "(contractions, alternative words) in accepted_answers. For open formats give a model answer and several "
        "accepted variants.\n"
        "- instruction: in French, precise (say which form/rule to use when needed). prompt: the exercise itself.\n"
        "- explanation_fr: the rule of the lesson applied to THIS item (1-3 sentences, correct natural French).\n"
        "- extra_example: another English example of the rule followed by its French translation in brackets.\n"
        "- skill: recognize / know / apply / translate / produce. difficulty: 1-3.\n"
        "- grading_focus: exactly what must be checked to accept an answer (the targeted structure).\n"
        "- Double-check every answer: it must be 100% correct English and respect the lesson.\n"
        "intro_fr: 2-4 sentences in French presenting the step (what to pay attention to).")
    return "\n".join(lines)


def eval_prompt(item, answer, notion, level):
    fmt = item.get("format", "")
    refs = [item.get("answer", "")] + list(item.get("accepted_answers") or [])
    lang = "French" if fmt == "translate_en_fr" else (
        "English; for 'open' questions an explanation in French is also acceptable")
    rule = ""
    if notion:
        rule = (f"Rule of the learner's lesson ({notion.get('name', '')}): {notion.get('rule_fr', '')}"
                + (f" Forms: {'; '.join(notion.get('forms') or [])}." if notion.get("forms") else "")
                + (f" Exceptions: {'; '.join(notion.get('exceptions') or [])}." if notion.get("exceptions") else ""))
    return (
        "A French-speaking learner is revising their OWN English lesson.\n"
        f"{rule}\n"
        f"Exercise type: {LESSON_FORMATS.get(fmt, (fmt,))[0]}\n"
        f"Instruction (French): {item.get('instruction', '')}\n"
        f"Exercise: {item.get('prompt', '')}\n"
        f"What must be checked: {item.get('grading_focus', '')}\n"
        f"Reference answer(s): {' | '.join(r for r in refs if r)}\n"
        f"Expected language of the answer: {lang}\n"
        f"Learner's answer: \"{answer}\"\n"
        f"Language level of the exercise: {level} (it never lowers the grammatical requirements of the lesson).\n\n"
        "GRADING RULES:\n"
        "1. A different answer is CORRECT when it is grammatically correct, fulfils the instruction, keeps the "
        "meaning and uses the targeted structure when the instruction requires it. NEVER mark an answer wrong only "
        "because it differs from the reference.\n"
        "2. The rules of the lesson are always mandatory: a wrong form of the targeted structure is incorrect.\n"
        "3. Ignore capital letters, final punctuation, contracted vs full forms.\n"
        "4. error_type: none = fully correct; unnatural = grammatically correct but not idiomatic (correct=true); "
        "spelling = only a spelling slip NOT on the targeted form (correct=true, mention it); a spelling error ON "
        "the targeted form (apostrophe, ending...) is 'grammar' (correct=false); grammar; meaning (wrong meaning "
        "or mistranslation); incomplete (part of the task missing); off_task.\n"
        "5. confidence: 'low' if the answer could be acceptable depending on interpretation or if the reference "
        "itself looks wrong (judge the answer on its merits and say so).\n"
        "feedback_fr: 2-4 sentences in correct French: why the answer is correct or incorrect, quoting the rule of "
        "the lesson. corrected_answer: the learner's answer minimally corrected (identical if correct). rework_fr: "
        "if incorrect, the precise point to rework (short), else empty."
    )
