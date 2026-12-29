"""Quiz questions as text: read them from plain text, write them back, export for Moodle (GIFT) and Google Forms, and make version B.
No Word in here: the Word file of a quiz is made in docs_handouts.py."""
from __future__ import annotations

import re
from typing import Optional

_OPT = re.compile(r"^\s*\(?([A-Ha-h])[\)\.\-:]\s+(.*\S)\s*$")
_ANS = re.compile(r"^\s*(?:answer|ans|الإجابة|الاجابة)\s*[:：\-]\s*(.*\S)\s*$", re.I)
_QNUM = re.compile(r"^\s*(?:Q\s*)?\d+\s*[\.\)\-:]\s*", re.I)
_PAIR = re.compile(r"^\s*(.+?)\s*(?:=|->|→|=>|\|)\s*(.+?)\s*$")
_TYPE_TAG = re.compile(r"^\s*\[(mcq|tf|true.?false|match(?:ing)?|essay|fill(?:.?blank)?|short)\]\s*", re.I)
QUESTION_TYPES = ("mcq", "tf", "match", "essay", "fill")


def _kind(q: dict) -> str:
    if q["pairs"]:
        return "match"
    if q["options"]:
        vals = [o[1].strip().lower().rstrip(".") for o in q["options"]]
        return "tf" if len(vals) == 2 and set(vals) <= {"true", "false", "صح", "خطأ", "خطا"} else "mcq"
    return "fill" if "___" in q["q"] else "essay"


def parse_quiz(text: str) -> list[dict]:
    """Questions as plain text. '1. Question?' then 'a) ...' lines (multiple choice / true-false), or 'term = match' lines (matching),
    or nothing (essay / fill the blank). Optional 'Answer: ...' line. Every numbered line starts a new question."""
    questions: list[dict] = []
    cur: Optional[dict] = None
    for raw in str(text or "").replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            continue
        m_ans, m_opt = _ANS.match(line), _OPT.match(line)
        if m_ans and cur:
            cur["answer"] = m_ans.group(1).strip().strip("()")
        elif m_opt and cur and not _QNUM.match(line):
            cur["options"].append((m_opt.group(1).upper(), m_opt.group(2)))
        elif cur and (cur["type"].startswith("match") or cur["pairs"] or "match" in cur["q"].lower() or "وصل" in cur["q"]) and not _QNUM.match(line) and _PAIR.match(line) and not line.endswith("?"):
            m = _PAIR.match(line)
            cur["pairs"].append((m.group(1), m.group(2)))
        else:
            numbered = bool(_QNUM.match(line))
            if cur is None or numbered or cur["options"] or cur["answer"] or cur["pairs"]:
                cur = {"q": "", "options": [], "answer": "", "pairs": [], "type": ""}
                questions.append(cur)
            body = _QNUM.sub("", line)
            tag = _TYPE_TAG.match(body)
            if tag:
                cur["type"] = tag.group(1).lower()
                body = body[tag.end():]
            cur["q"] = (cur["q"] + " " + body).strip()
    out = []
    for q in questions:
        if not q["q"]:
            continue
        if q["type"].startswith("match") and not q["pairs"]:
            q["pairs"] = []
        q["type"] = _kind(q)
        out.append(q)
    return out


def question_to_text(q: dict, n: int = 1) -> str:
    """One question back as the plain text parse_quiz reads (so a saved question and a typed one are the same thing)."""
    lines = [f"{n}. {'[match] ' if q.get('type') == 'match' else ''}{str(q.get('q', '')).strip()}"]
    lines += [f"{str(letter).lower()}) {text}" for letter, text in q.get("options") or []]
    lines += [f"{a} = {b}" for a, b in q.get("pairs") or []]
    if str(q.get("answer", "")).strip():
        lines.append(f"Answer: {str(q['answer']).strip()}")
    return "\n".join(lines)


def _right_option(q: dict) -> str:
    """The text of the correct choice of a multiple-choice or true/false question ('' when no answer is given)."""
    ans = str(q.get("answer", "")).strip().strip("()").upper()
    for letter, text in q.get("options") or []:
        if ans and (ans == str(letter).upper() or ans == text.strip().upper()):
            return text
    return ""


def quiz_to_gift(questions: list[dict], title: str = "Quiz") -> str:
    """Moodle's GIFT text format (Question bank > Import > GIFT). Questions without a usable answer become essay questions."""
    def esc(x):
        return re.sub(r"([~=#{}:\\])", r"\\\1", str(x))
    lines = [f"// {title}", f"$CATEGORY: {esc(title)}", ""]
    for i, q in enumerate(questions, 1):
        kind = q.get("type") or _kind(q)
        head = f"::Q{i}:: "
        text = esc(q["q"])
        if kind == "match" and len(q.get("pairs") or []) >= 3:
            body = " ".join(f"={esc(a)} -> {esc(b)}" for a, b in q["pairs"])
            lines.append(f"{head}{text} {{ {body} }}")
        elif kind in ("mcq", "tf") and q.get("options") and _right_option(q):
            right = _right_option(q)
            if kind == "tf":
                lines.append(f"{head}{text} {{{'TRUE' if right.strip().lower().rstrip('.') in ('true', 'صح') else 'FALSE'}}}")
            else:
                body = " ".join(("=" if text_ == right else "~") + esc(text_) for _l, text_ in q["options"])
                lines.append(f"{head}{text} {{ {body} }}")
        elif kind == "fill" and str(q.get("answer", "")).strip() and "___" in q["q"]:
            lines.append(head + re.sub(r"_{3,}", "{=" + esc(str(q["answer"]).strip()) + "}", esc(q["q"]), count=1).replace("\\{", "{").replace("\\}", "}").replace("\\=", "="))
        else:
            lines.append(f"{head}{text} {{}}")
        lines.append("")
    return "\n".join(lines)


def quiz_to_forms_script(questions: list[dict], title: str = "Quiz") -> str:
    """A Google Apps Script that builds the quiz as a Google Form (script.google.com > New project > paste > Run createQuiz)."""
    import json
    j = lambda x: json.dumps(str(x), ensure_ascii=False)
    out = ["function createQuiz() {", f"  var form = FormApp.create({j(title)});", "  form.setIsQuiz(true);", "  var it;"]
    for q in questions:
        kind = q.get("type") or _kind(q)
        if kind in ("mcq", "tf") and q.get("options"):
            right = _right_option(q)
            out.append(f"  it = form.addMultipleChoiceItem().setTitle({j(q['q'])}).setPoints(1).setRequired(false);")
            out.append("  it.setChoices([" + ", ".join(f"it.createChoice({j(t_)}, {'true' if t_ == right and right else 'false'})" for _l, t_ in q["options"]) + "]);")
        elif kind == "match" and q.get("pairs"):
            rights = [b for _a, b in q["pairs"]]
            for a, b in q["pairs"]:
                out.append(f"  it = form.addListItem().setTitle({j(q['q'] + ' — ' + a)}).setPoints(1).setRequired(false);")
                out.append("  it.setChoices([" + ", ".join(f"it.createChoice({j(r_)}, {'true' if r_ == b else 'false'})" for r_ in rights) + "]);")
        else:
            long = kind == "essay"
            out.append(f"  it = form.{'addParagraphTextItem' if long else 'addTextItem'}().setTitle({j(q['q'])}).setPoints(1).setRequired(false);")
            if str(q.get("answer", "")).strip():
                out.append(f"  it.setGeneralFeedback(FormApp.createFeedback().setText({j('Answer: ' + str(q['answer']).strip())}).build());")
    out += ["  Logger.log('Edit: ' + form.getEditUrl());", "  Logger.log('Students: ' + form.getPublishedUrl());", "}", ""]
    return "\n".join(out)


def shuffled_version(questions: list[dict], seed: int = 7) -> list[dict]:
    """Version B of a quiz: the questions in another order, and the choices of every multiple-choice question in another order
    (the answer letter follows its choice). True/false and matching keep their order, so nothing becomes confusing."""
    import random
    rnd = random.Random(seed)
    out = []
    for q in questions:
        q = {**q, "options": list(q.get("options") or []), "pairs": list(q.get("pairs") or [])}
        if q.get("type") == "mcq" and len(q["options"]) > 1:
            letters = [o[0] for o in q["options"]]
            texts = [o[1] for o in q["options"]]
            order = list(range(len(texts)))
            rnd.shuffle(order)
            if order == list(range(len(texts))):
                order = order[1:] + order[:1]
            ans = str(q.get("answer", "")).strip().strip("()").upper()[:1]
            if ans in letters:
                q["answer"] = letters[order.index(letters.index(ans))]
            q["options"] = [(letters[i], texts[order[i]]) for i in range(len(texts))]
        out.append(q)
    rnd.shuffle(out)
    return out
