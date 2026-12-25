#!/usr/bin/env python3
"""Make the question papers and the answer key as two Word files from JSON. Standard library only.

Usage: python make_documents.py SPEC.json [MORE.json ...] [--outdir FOLDER] [--pdf]
The JSON format is described in references/document-spec.md.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

LEVELS = ("easy", "medium", "hard")
MAX_MARKS = 1000  # also rejects Infinity and absurdly large numbers
LABEL = "Practice material. It does not predict the real exam. Check answers against your notes."
GENERAL_NOTE = "uses general knowledge beyond the course material."
ILLEGAL_XML = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
TEXT_WIDTH = 9638  # A4 width minus margins, in twentieths of a point
WORDS_PER_MINUTE = 22  # the fast end of handwriting speed in an exam
# The table in answer-writing.md: (highest mark in the band, most words worth writing).
BANDS = ((3, 90), (7, 300), (10, 650), (14, 800), (MAX_MARKS, 1100))
PART_FIELDS = {"text", "context", "options", "answer", "framework_spotter", "marks_breakdown", "tips",
               "general_knowledge", "numerical", "answer_option"}
LABEL_FIELDS = ("objective", "topic", "source")
FIELDS = {
    "file": {"course", "details", "instructions", "total_marks", "duration_minutes", "objective_marks",
             "guide", "sets", "assumptions", "past_questions", "difficulty_mix", "taught_from"},
    "set": {"name", "coverage", "context", "sections"},
    "section": {"heading", "note", "context", "attempt", "questions"},
    "question": PART_FIELDS | {"marks", "difficulty", "alternative", *LABEL_FIELDS},
    "alternative": PART_FIELDS | {"difficulty", *LABEL_FIELDS},
}


class PdfError(Exception):
    """PDF could not be made. The Word files are unaffected."""


# ---------------------------------------------------------------- checking

def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_list_of_text(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_block(block: object) -> bool:
    if isinstance(block, str):
        return True
    if not isinstance(block, dict) or len(block) != 1:
        return False
    kind, value = next(iter(block.items()))
    if kind == "heading":
        return _is_text(value)
    if kind in ("bullets", "numbered"):
        return _is_list_of_text(value)
    if kind == "table":
        return isinstance(value, list) and bool(value) and all(
            isinstance(row, list) and row and all(isinstance(c, (str, int, float)) for c in row) for row in value
        )
    return False


def _has_content(block: object) -> bool:
    """True when a readable block says something. A heading alone is not an answer."""
    if isinstance(block, str):
        return bool(block.strip())
    if not _is_block(block) or "heading" in block:
        return False
    value = next(iter(block.values()))
    if "table" in block:
        value = [cell for row in value for cell in row]
    return any(str(item).strip() for item in value)


def _check_fields(item: dict, kind: str, name: str, problems: list[str]) -> None:
    """A misspelt field would otherwise be dropped without a word, and its content with it."""
    for key in item:
        if key not in FIELDS[kind]:
            problems.append(f"{name}: unknown field '{key}' (allowed: {', '.join(sorted(FIELDS[kind]))})")


def _check_blocks(item: dict, key: str, name: str, problems: list[str]) -> None:
    blocks = item.get(key, [])
    if not isinstance(blocks, list) or not all(_is_block(b) for b in blocks):
        problems.append(f"{name}: unreadable block in '{key}'")


def _is_mcq(part: dict, marks: object) -> bool:
    return bool(part.get("options")) and _number(marks) and marks <= 2


def _check_part(part: dict, name: str, problems: list[str], mcq: bool = False) -> None:
    """Checks shared by a question and its OR alternative."""
    if not _is_text(part.get("text")):
        problems.append(f"{name}: no question text")
    for key in ("context", "answer"):
        _check_blocks(part, key, name, problems)
    if part.get("difficulty") not in LEVELS:
        problems.append(f"{name}: difficulty must be easy, medium or hard")
    for key in LABEL_FIELDS:
        if not _is_text(part.get(key)):
            problems.append(f"{name}: no {key}")
    answer = part.get("answer")
    if not isinstance(answer, list) or not any(_has_content(b) for b in answer):
        problems.append(f"{name}: no answer")
    if not isinstance(part.get("general_knowledge", False), bool):
        problems.append(f"{name}: 'general_knowledge' must be true or false, without quotes")
    options = part.get("options", [])
    if not isinstance(options, list) or not all(_is_text(o) for o in options):
        problems.append(f"{name}: options must be a list of text, with none blank")
    elif mcq:
        right = part.get("answer_option")
        if type(right) is not int or not 0 < right <= len(options):
            problems.append(f"{name}: 'answer_option' must be the number of the correct option (1 for the first)")
        else:
            lead = re.match(r"\W*(?:option\s+)?\(([a-z])\)", _flat(part.get("answer", [])).strip(), re.I)
            if lead and lead.group(1).lower() != chr(96 + right):
                problems.append(f"{name}: the answer says ({lead.group(1)}) but 'answer_option' is {right}")
    if not isinstance(part.get("numerical", False), bool):
        problems.append(f"{name}: 'numerical' must be true or false, without quotes")
    if not (_is_text(part.get("framework_spotter")) or mcq and "framework_spotter" not in part):
        problems.append(f"{name}: no framework_spotter")
    tips = part.get("tips")
    if not (mcq and tips is None) and (
            not isinstance(tips, list) or not tips or not all(_is_text(tip) for tip in tips)):
        problems.append(f"{name}: 'tips' must be a non-empty list of text, with none blank")


def _sections(spec: dict):
    return [section for item in spec["sets"] for section in item["sections"]]


def _questions(spec: dict) -> list[dict]:
    return [q for section in _sections(spec) for q in section["questions"]]


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= MAX_MARKS


def _total_marks(item: dict) -> float:
    total = 0
    for section in item["sections"]:
        marks = [q["marks"] for q in section["questions"]]
        total += marks[0] * section["attempt"] if section.get("attempt") else sum(marks)
    return total


def merge(specs: list) -> dict:
    """Join several spec files. 'sets' and 'guide' are appended; other keys must agree."""
    merged: dict = {}
    for spec in specs:
        if not isinstance(spec, dict):
            raise ValueError("each file must hold one JSON object")
        for key, value in spec.items():
            if key in ("sets", "guide"):
                if not isinstance(value, list):
                    raise ValueError(f"'{key}' must be a list")
                merged.setdefault(key, []).extend(value)
            elif merged.setdefault(key, value) != value:
                raise ValueError(f"'{key}' differs between files")
    return merged


def _check_breakdown(part: dict, marks: object, name: str, problems: list[str]) -> None:
    rows = part.get("marks_breakdown")
    if not isinstance(rows, list) or not rows or not all(
        isinstance(r, list) and len(r) == 2 and _is_text(r[0]) and _number(r[1]) for r in rows
    ):
        problems.append(f"{name}: 'marks_breakdown' must be a list of [component, marks]")
    elif _number(marks) and abs(sum(r[1] for r in rows) - marks) > 1e-9:
        problems.append(f"{name}: marks_breakdown adds to {sum(r[1] for r in rows):g}, not {marks:g}")


def _flat(value: object) -> str:
    if isinstance(value, dict):
        return " ".join(_flat(v) for v in value.values())
    if isinstance(value, list):
        return " ".join(_flat(v) for v in value)
    return str(value)


def _same_key(part: dict, shared: list) -> str:
    """Wording and data of a question, ignoring case, spacing and punctuation."""
    text = _flat([shared, part.get("context", []), part.get("options", []), part["text"]]).lower()
    text = re.sub(r"(?<!\d)[.,]|[.,](?!\d)|[;:!?\"'()\[\]*\u2018\u2019\u201c\u201d\u2013\u2014-]", " ", text)
    return " ".join(text.split())


def _check_coverage(spec: dict, problems: list[str]) -> None:
    """Every set is a full mock paper, so each must cover the same objectives."""
    wanted = spec.get("objective_marks")
    if wanted is not None and not (isinstance(wanted, dict) and wanted and all(_number(v) for v in wanted.values())):
        problems.append("'objective_marks' must map each objective to its marks")
        return
    covered = {}
    for item in spec["sets"]:
        marks: dict[str, float] = {}
        for section in item["sections"]:
            for question in section["questions"]:
                objective = str(question.get("objective"))
                marks[objective] = marks.get(objective, 0) + question["marks"]
        covered[str(item.get("name"))] = marks
    required = set(wanted) if wanted else set().union(*covered.values())
    for item in spec["sets"]:
        label = str(item.get("name"))
        marks = covered[label]
        missing = sorted(required - set(marks))
        if missing:
            problems.append(f"{label}: does not cover {', '.join(missing)}")
        if wanted:
            for objective in sorted(set(marks) - required):
                problems.append(f"{label}: '{objective}' is not in objective_marks")
            if not any(s.get("attempt") for s in item["sections"]):
                for objective in sorted(required & set(marks)):
                    if abs(marks[objective] - wanted[objective]) > 1e-9:
                        problems.append(f"{label}: {objective} has {marks[objective]:g} marks, "
                                        f"not {wanted[objective]:g}")


def answer_words(item: dict) -> int:
    """Words a student would write for one set, counting only the questions to be attempted."""
    total = 0.0
    for section in item["sections"]:
        questions = section["questions"]
        share = section["attempt"] / len(questions) if section.get("attempt") else 1
        total += share * sum(len(_flat(q["answer"]).split()) for q in questions)
    return round(total)


def target_words(marks: float, spec: dict) -> int:
    """The length to aim for: the time budget, or the most the marks are worth if that is less."""
    most = next(words for top, words in BANDS if marks <= top)
    return int(min(most, marks * spec["duration_minutes"] * 0.85 * 20 / spec["total_marks"]))


def fewest_words(part: dict, marks: float, spec: dict) -> int:
    """The shortest answer that still earns its marks in the time the exam allows."""
    if _is_mcq(part, marks):
        return 0
    return int(target_words(marks, spec) * (0.4 if part.get("numerical") else 0.85))


def _check_depth(spec: dict, problems: list[str]) -> None:
    for item in spec["sets"]:
        number = 0
        for section in item["sections"]:
            for question in section["questions"]:
                number += 1
                parts = [(question, "")] + ([(question["alternative"], " (OR)")] if "alternative" in question else [])
                for part, label in parts:
                    words = len(_flat(part["answer"]).split())
                    least = fewest_words(part, question["marks"], spec)
                    if words < least:
                        problems.append(f"{item['name']} Q{number}{label}: answer is {words} words; "
                                        f"aim for about {target_words(question['marks'], spec)} for {question['marks']:g} marks "
                                        f"(at least {least}) by developing the thinnest part of the marks breakdown, before the conclusion")


def _plain_words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def _too_close(one: str, two: str) -> bool:
    a, b = _plain_words(one), _plain_words(two)
    if not a or not b:
        return False
    shared = len(set(a.split()) & set(b.split())) / len(set(a.split()) | set(b.split()))
    return shared >= 0.7 or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _check_past(spec: dict, problems: list[str]) -> None:
    past = spec.get("past_questions", [])
    if not _is_list_of_text(past):
        problems.append("'past_questions' must be a list of text")
        return
    for item in spec["sets"]:
        questions = [q for s in item["sections"] for q in s["questions"]]
        for number, question in enumerate(questions, 1):
            parts = [(question, "")] + ([(question["alternative"], " (OR)")] if "alternative" in question else [])
            for part, label in parts:
                match = next((old for old in past if _too_close(part["text"], old)), None)
                if match:
                    problems.append(f"{item['name']} Q{number}{label}: too close to a past question: \"{match}\"")


def _check_letters(spec: dict, problems: list[str]) -> None:
    picked = [q["answer_option"] for q in _questions(spec) if _is_mcq(q, q["marks"])]
    for option in sorted(set(picked)):
        share = picked.count(option) / len(picked)
        if len(picked) >= 5 and share > 0.5:
            problems.append(f"{picked.count(option)} of {len(picked)} multiple-choice answers are option "
                            f"({chr(96 + option)}): reorder the options so the correct letter varies")


def _closest_mix(spec: dict, wanted: dict) -> float:
    """The smallest possible worst gap from 'wanted', trying every level for every question."""
    marks = []
    for section in _sections(spec):
        questions = section["questions"]
        share = section["attempt"] / len(questions) if section.get("attempt") else 1
        marks += [round(question["marks"] * share * 100) for question in questions]
    total, reachable = sum(marks), {(0, 0)}
    for value in marks:
        reachable = {pair for easy, medium in reachable
                     for pair in ((easy + value, medium), (easy, medium + value), (easy, medium))}
    return min(max(abs(100 * got / total - wanted[level])
                   for level, got in zip(LEVELS, (easy, medium, total - easy - medium)))
               for easy, medium in reachable)


def _check_mix(spec: dict, problems: list[str]) -> None:
    wanted = spec.get("difficulty_mix")
    if wanted is None:
        return
    if not (isinstance(wanted, dict) and set(wanted) == set(LEVELS)
            and all(isinstance(v, (int, float)) and 0 <= v <= 100 for v in wanted.values())
            and abs(sum(wanted.values()) - 100) <= 1):
        problems.append("'difficulty_mix' must give easy, medium and hard percentages adding to 100")
        return
    actual = difficulty_mix(spec)
    worst = max(abs(actual[level] - wanted[level]) for level in LEVELS)
    # A few large questions may be unable to get within 10 points; then the closest split passes.
    if worst > 10 and worst > _closest_mix(spec, wanted) + 1:
        show = lambda mix: ", ".join(f"{level} {mix[level]:g}%" for level in LEVELS)
        problems.append(f"difficulty across the sets is {show(actual)}; wanted about {show(wanted)}")


def validate(spec: object) -> list[str]:
    """Return every problem found, so they can all be fixed in one go."""
    if not isinstance(spec, dict):
        return ["the file must hold one JSON object"]
    problems: list[str] = []
    _check_fields(spec, "file", "file", problems)
    duration = spec.get("duration_minutes")
    if duration is not None and not _number(duration):
        problems.append("'duration_minutes' must be a number above 0, without quotes")
    if not _is_text(spec.get("course")):
        problems.append("'course' is missing")
    if "taught_from" not in spec or not _is_list_of_text(spec["taught_from"]):
        problems.append("'taught_from' is missing: list the slides, notes, cases or faculty answers the answers "
                        "rest on, or give [] if there were none")
    for key in ("details", "instructions", "assumptions"):
        if not _is_list_of_text(spec.get(key, [])):
            problems.append(f"'{key}' must be a list of text")
        elif key == "assumptions" and any(
                re.search(r"\b(difficulty|easy|medium|hard)\b", line, re.I) and re.search(r"\d\s*(%|/\s*\d)", line)
                for line in spec.get(key, [])):
            problems.append("leave difficulty percentages out of 'assumptions': the script prints the real mix")
    guide = spec.get("guide", [])
    if not isinstance(guide, list) or not all(_is_block(b) for b in guide):
        problems.append("unreadable block in 'guide'")
    total = spec.get("total_marks")
    if not _number(total):
        problems.append("'total_marks' must be a number above 0, without quotes")

    def shaped(item: object) -> bool:
        return isinstance(item, dict) and isinstance(item.get("sections"), list) and bool(item["sections"]) and all(
            isinstance(s, dict) and isinstance(s.get("questions"), list) and s["questions"]
            and all(isinstance(q, dict) for q in s["questions"]) for s in item["sections"])

    sets = spec.get("sets")
    if not isinstance(sets, list) or not sets or not all(shaped(item) for item in sets):
        return problems + ["'sets' must be a list; each set needs 'sections' with non-empty 'questions'"]

    names = [item.get("name") for item in sets]
    if not all(_is_text(n) for n in names) or len({str(n) for n in names}) != len(names):
        problems.append("every set needs its own 'name'")

    seen: dict[str, str] = {}
    for item in sets:
        label = str(item.get("name"))
        _check_fields(item, "set", label, problems)
        _check_blocks(item, "context", label, problems)
        if not isinstance(item.get("coverage", ""), str):
            problems.append(f"{label}: 'coverage' must be text")
        marks_ok = True
        number = 0
        for section in item["sections"]:
            _check_fields(section, "section", label, problems)
            _check_blocks(section, "context", label, problems)
            for key in ("heading", "note"):
                if not isinstance(section.get(key, ""), str):
                    problems.append(f"{label}: section '{key}' must be text")
            for question in section["questions"]:
                number += 1
                name = f"{label} Q{number}"
                marks = question.get("marks")
                _check_part(question, name, problems, _is_mcq(question, marks))
                if not _number(marks):
                    problems.append(f"{name}: marks must be a number above 0")
                    marks_ok = False
                if not (_is_mcq(question, marks) and "marks_breakdown" not in question):
                    _check_breakdown(question, marks, name, problems)
                _check_fields(question, "question", name, problems)
                parts = [(question, name)]
                if "alternative" in question:
                    other = question["alternative"]
                    if isinstance(other, dict):
                        parts.append((other, f"{name} (OR)"))
                        _check_fields(other, "alternative", f"{name} (OR)", problems)
                        _check_part(other, f"{name} (OR)", problems, _is_mcq(other, marks))
                        if not (_is_mcq(other, marks) and "marks_breakdown" not in other):
                            _check_breakdown(other, marks, f"{name} (OR)", problems)
                        if _is_text(other.get("objective")) and other["objective"] != question.get("objective"):
                            problems.append(f"{name} (OR): must test the same objective as the question it replaces")
                    else:
                        problems.append(f"{name}: 'alternative' must be an object")
                shared = [item.get("context", []), section.get("context", [])]
                for part, part_name in parts:
                    if _is_text(part.get("text")):
                        key = _same_key(part, shared)
                        if key in seen:
                            problems.append(f"{part_name}: same question as {seen[key]}")
                        seen[key] = part_name
            attempt = section.get("attempt")
            if attempt is None:
                continue
            if type(attempt) is not int or not 0 < attempt < len(section["questions"]):
                problems.append(f"{label}: 'attempt' must be a whole number below its question count")
                marks_ok = False
            elif marks_ok and len({q["marks"] for q in section["questions"]}) > 1:
                problems.append(f"{label}: a choice section needs equal marks on its questions")
                marks_ok = False
        if marks_ok and _number(total) and abs(_total_marks(item) - total) > 1e-9:
            problems.append(f"{label}: adds up to {_total_marks(item):g}, not total_marks {total:g}")
    if not problems:  # these need every question to be well formed
        _check_coverage(spec, problems)
        _check_past(spec, problems)
        _check_mix(spec, problems)
        _check_letters(spec, problems)
        if duration:
            _check_depth(spec, problems)
        if duration:
            for item in spec["sets"]:
                words, limit = answer_words(item), int(duration * WORDS_PER_MINUTE)
                if words > limit:
                    problems.append(f"{item['name']}: model answers total {words} words, but about {limit} "
                                    f"can be written in {duration:g} minutes. Shorten them")
    return problems


def difficulty_mix(spec: dict) -> dict[str, int]:
    """Share of each level in percent by marks, across all sets."""
    weights = dict.fromkeys(LEVELS, 0.0)
    for section in _sections(spec):
        questions = section["questions"]
        share = section["attempt"] / len(questions) if section.get("attempt") else 1
        for question in questions:
            weights[question["difficulty"]] += question["marks"] * share
    total = sum(weights.values())
    return {level: round(100 * weight / total) for level, weight in weights.items()}


# ---------------------------------------------------------------- Word XML

INLINE = re.compile(
    r"\*\*(?P<bold>.+?)\*\*"
    r"|(?<![\w*])\*(?=[^\s*])(?P<italic>[^*\n]+?)(?<=[^\s*])\*(?![\w*])"
    r"|`(?P<code>[^`\n]+)`", re.S)


def _run(text: str, bold: bool, italic: bool) -> str:
    props = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "")
    body = "<w:br/>".join(f'<w:t xml:space="preserve">{escape(line)}</w:t>' for line in text.split("\n"))
    return f"<w:r>{f'<w:rPr>{props}</w:rPr>' if props else ''}{body}</w:r>"


def _runs(text: str, bold: bool = False, italic: bool = False) -> str:
    """Runs for one string: **bold**, *italic*, `code` marks removed, newlines become line breaks."""
    text = ILLEGAL_XML.sub(" ", str(text))
    out, end = [], 0
    for match in INLINE.finditer(text):
        if match.start() > end:
            out.append(_run(text[end:match.start()], bold, italic))
        if match["bold"] is not None:
            out.append(_runs(match["bold"], True, italic))
        elif match["italic"] is not None:
            out.append(_runs(match["italic"], bold, True))
        else:
            out.append(_run(match["code"], bold, italic))
        end = match.end()
    if end < len(text):
        out.append(_run(text[end:], bold, italic))
    return "".join(out)


def _p(text: str, style: str = "", bold: bool = False, keep: bool = False) -> str:
    props = f'<w:pStyle w:val="{style}"/>' if style else ""
    props += "<w:keepNext/>" if keep else ""
    props = f"<w:pPr>{props}</w:pPr>" if props else ""
    return f"<w:p>{props}{_runs(text, bold)}</w:p>"


def _table(rows: list[list]) -> str:
    """A bordered table whose first row is the header."""
    columns = max(len(row) for row in rows)
    widths = [TEXT_WIDTH // columns] * columns
    if columns == 2 and str(rows[0][-1]) == "Marks":
        widths = [TEXT_WIDTH - 1200, 1200]
    borders = "".join(
        f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="808080"/>'
        for side in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    xml = [f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblBorders>{borders}</w:tblBorders>'
           '<w:tblCellMar><w:left w:w="100" w:type="dxa"/><w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr>']
    xml.append("<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>")
    for index, row in enumerate(rows):
        header = "<w:trPr><w:cantSplit/>" + ("<w:tblHeader/>" if index == 0 else "") + "</w:trPr>"
        keep = len(rows) <= 12 and index < len(rows) - 1  # a short table moves to the next page whole
        shade = '<w:shd w:val="clear" w:color="auto" w:fill="D9E2F3"/>' if index == 0 else ""
        cells = "".join(
            f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/>{shade}</w:tcPr>{_p(cell, "Cell", index == 0, keep)}</w:tc>'
            for w, cell in zip(widths, [*row, *[""] * (columns - len(row))])
        )
        xml.append(f"<w:tr>{header}{cells}</w:tr>")
    xml.append("</w:tbl>")
    return "".join(xml) + _p("")  # Word needs a paragraph between two tables


LINE_MARK = re.compile(r"^\s*(#{1,6}|[-*\u2022]|\d+\.)\s+(.*)$")


def _text_block(text: str) -> str:
    """A paragraph. Markdown headings and lists typed inside it are laid out, not printed as symbols."""
    lines = text.split("\n")
    if not any(LINE_MARK.match(line) for line in lines):
        return _p(text)
    xml = []
    for line in lines:
        match = LINE_MARK.match(line)
        if not match:
            if line.strip():
                xml.append(_p(line))
        elif match[1].startswith("#"):
            xml.append(_p(match[2], "Heading3"))
        else:
            mark = match[1] if match[1][0].isdigit() else "\u2022"
            xml.append(_p(f"{mark} {match[2]}", "Item"))
    return "".join(xml)


def _blocks(blocks: list) -> str:
    xml = []
    for block in blocks:
        if isinstance(block, str):
            xml.append(_text_block(block))
        elif "heading" in block:
            xml.append(_p(block["heading"], "Heading3"))
        elif "bullets" in block:
            xml += [_p(f"\u2022 {item}", "Item") for item in block["bullets"]]
        elif "numbered" in block:
            xml += [_p(f"{i}. {item}", "Item") for i, item in enumerate(block["numbered"], 1)]
        else:
            xml.append(_table(block["table"]))
    return "".join(xml)


def _question_part(part: dict, prefix: str) -> str:
    xml = [_p(f"{prefix}{part['text']}", "Question"), _blocks(part.get("context", []))]
    xml += [_p(f"({chr(97 + i)}) {option}", "Item") for i, option in enumerate(part.get("options", []))]
    return "".join(xml)


PAGE_BREAK = '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'


def _body(spec: dict, with_answers: bool) -> str:
    kind = "Exam-ready answer key and scoring guide" if with_answers else "Practice question papers"
    xml = [_p(spec["course"], "Title"), _p(kind, "Subtitle")]
    # Marks and time are added here, so ones typed into 'details' would print twice or disagree.
    added = r"\s*((max(imum|\.)?|total)\s+)?marks\b" + (r"|\s*(time|duration)\b" if spec.get("duration_minutes") else "")
    xml += [_p(line, "Subtitle") for line in spec.get("details", []) if not re.match(added, line, re.I)]
    if spec.get("duration_minutes"):
        xml.append(_p(f"Time: {_duration(spec['duration_minutes'])}", "Subtitle"))
    xml.append(_p(f"Maximum marks: {spec['total_marks']:g}", "Subtitle"))
    xml.append(_p(LABEL, "Note"))
    if spec.get("assumptions"):
        xml.append(_p("Assumed for these papers", "Heading2"))
        xml += [_p(f"\u2022 {line}", "Item") for line in spec["assumptions"]]
    if spec.get("difficulty_mix"):
        mix = difficulty_mix(spec)
        xml.append(_p("Difficulty by marks: " + ", ".join(f"{level} {mix[level]}%" for level in LEVELS), "Note"))
    parts_all = [p for q in _questions(spec) for p in (q, q.get("alternative")) if p]
    all_general = not spec.get("taught_from") or all(p.get("general_knowledge") for p in parts_all)
    if with_answers:
        if all_general:
            xml.append(_p(f"Note: every answer here {GENERAL_NOTE}", "Note"))
        xml.append(_blocks(spec.get("guide", [])))
    elif spec.get("instructions"):
        xml.append(_p("General instructions (all sets)", "Heading2"))
        xml += [_p(f"{i}. {line}", "Item") for i, line in enumerate(spec["instructions"], 1)]

    for item in spec["sets"]:
        xml.append(PAGE_BREAK)
        xml.append(_p(item["name"] + (" - answer key" if with_answers else ""), "Heading1"))
        if item.get("coverage"):
            xml.append(_p(item["coverage"], "Note"))
        if not with_answers:  # a set printed on its own still needs the rules
            timing = f"  |  Time: {_duration(spec['duration_minutes'])}" if spec.get("duration_minutes") else ""
            xml.append(_p(f"Maximum marks: {spec['total_marks']:g}{timing}", "Note"))
            xml += [_p(line, "Note") for line in spec.get("instructions", [])]
        xml.append(_blocks(item.get("context", [])))
        number = 0
        for section in item["sections"]:
            if section.get("heading"):
                xml.append(_p(section["heading"], "Heading2"))
            said = {_plain_words(line) for line in spec.get("instructions", [])}
            if section.get("note") and _plain_words(section["note"]) not in said:
                xml.append(_p(section["note"], "Note"))
            xml.append(_blocks(section.get("context", [])))
            for question in section["questions"]:
                number += 1
                marks = f"  [{question['marks']:g} mark{'' if question['marks'] == 1 else 's'}]"
                parts = [(question, f"Q{number}. ")]
                if "alternative" in question:
                    parts.append((question["alternative"], f"Q{number} (alternative). "))
                for index, (part, prefix) in enumerate(parts):
                    if index:
                        xml.append(_p("OR", "Subtitle", True))
                    xml.append(_question_part({**part, "text": part["text"] + marks}, prefix))
                    if with_answers:
                        xml.append(_answer(part, note=not all_general))

    if with_answers:
        rows = [["Set", "Question", "Objective", "Topic", "Difficulty", "Source"]]
        for item in spec["sets"]:
            questions = [q for s in item["sections"] for q in s["questions"]]
            for number, question in enumerate(questions, 1):
                parts = [(question, f"Q{number}")]
                if "alternative" in question:
                    parts.append((question["alternative"], f"Q{number} (OR)"))
                rows += [[item["name"], label, part["objective"], part["topic"], part["difficulty"], part["source"]]
                         for part, label in parts]
        xml += [PAGE_BREAK, _p("Where each question comes from", "Heading1"), _table(rows)]
    return "".join(xml)


def _duration(minutes: float) -> str:
    hours, rest = divmod(minutes, 60)
    words = [f"{n:g} {unit}{'' if n == 1 else 's'}" for n, unit in ((hours, "hour"), (rest, "minute")) if n]
    return " ".join(words)


def _answer(part: dict, note: bool = True) -> str:
    xml = []
    if part.get("framework_spotter"):
        xml.append(_p(f"**How to spot the framework:** {part['framework_spotter']}", "Spotter"))
    if part.get("marks_breakdown"):
        xml += [_p("Marks synopsis", "Heading3"),
                _table([["Component", "Marks"], *[[name, f"{marks:g}"] for name, marks in part["marks_breakdown"]]])]
    xml.append(_p("Model answer", "Heading3"))
    if part.get("options") and part.get("answer_option"):
        right = part["answer_option"]
        xml.append(_p(f"**Correct option: ({chr(96 + right)}) {part['options'][right - 1]}**"))
    xml.append(_blocks(part["answer"]))
    if note and part.get("general_knowledge"):
        xml.append(_p(f"Note: this answer {GENERAL_NOTE}", "Note"))
    if part.get("tips"):
        xml.append(_p("Scoring tips", "Heading3"))
        xml += [_p(f"\u2022 {tip}", "Item") for tip in part["tips"]]
    return "".join(xml)


W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def _style(name: str, size: int, *, bold=False, italic=False, center=False, indent=0, before=0, after=120,
           keep_next=False, outline=None) -> str:
    paragraph = ("<w:keepNext/>" if keep_next else "") + f'<w:spacing w:before="{before}" w:after="{after}"/>'
    paragraph += f'<w:ind w:left="{indent}" w:hanging="{240 if indent else 0}"/>' if indent else ""
    paragraph += '<w:jc w:val="center"/>' if center else ""
    paragraph += f'<w:outlineLvl w:val="{outline}"/>' if outline is not None else ""
    run = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "") + f'<w:sz w:val="{size}"/>'
    display = re.sub(r"Heading(\d)", r"heading \1", name)
    return (f'<w:style w:type="paragraph" w:styleId="{name}"><w:name w:val="{display}"/>'
            f"<w:pPr>{paragraph}</w:pPr><w:rPr>{run}</w:rPr></w:style>")


def _styles() -> str:
    return "".join([
        HEADER, f"<w:styles {W_NS}>",
        '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>'
        '<w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>',
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
        '<w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:style>',
        _style("Title", 32, bold=True, center=True, after=60),
        _style("Subtitle", 24, center=True, after=40),
        _style("Note", 19, italic=True),
        _style("Heading1", 26, bold=True, before=240, keep_next=True, outline=0),
        _style("Heading2", 23, bold=True, before=160, keep_next=True, outline=1),
        _style("Heading3", 22, bold=True, before=80, after=60, keep_next=True, outline=2),
        _style("Question", 22, bold=True, before=200),
        _style("Item", 22, indent=600, after=60),
        _style("Cell", 19, after=0),
        _style("Spotter", 21, italic=True, before=60),
        "</w:styles>",
    ])


def _write_docx(path: Path, body: str) -> None:
    package = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    relations = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    parts = {
        "[Content_Types].xml": (
            f'{HEADER}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/word/document.xml" ContentType="{package}.document.main+xml"/>'
            f'<Override PartName="/word/styles.xml" ContentType="{package}.styles+xml"/>'
            f'<Override PartName="/word/footer1.xml" ContentType="{package}.footer+xml"/></Types>'
        ),
        "_rels/.rels": (
            f'{HEADER}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{relations}/officeDocument" Target="word/document.xml"/></Relationships>'
        ),
        "word/_rels/document.xml.rels": (
            f'{HEADER}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{relations}/styles" Target="styles.xml"/>'
            f'<Relationship Id="rId2" Type="{relations}/footer" Target="footer1.xml"/></Relationships>'
        ),
        "word/styles.xml": _styles(),
        "word/footer1.xml": (
            f'{HEADER}<w:ftr {W_NS}><w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
            '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p></w:ftr>'
        ),
        "word/document.xml": (
            f'{HEADER}<w:document {W_NS} xmlns:r="{relations}"><w:body>{body}<w:sectPr>'
            '<w:footerReference w:type="default" r:id="rId2"/>'
            '<w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/>'
            "</w:sectPr></w:body></w:document>"
        ),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)


def _set_aside(files: list[Path]) -> None:
    """Move an earlier run's files into 'older', so the main names are always the newest."""
    present = [f.with_suffix(ext) for f in files for ext in (".docx", ".pdf") if f.with_suffix(ext).exists()]
    if not present:
        return
    older = present[0].parent / "older"
    older.mkdir(exist_ok=True)
    number = 1
    while any((older / f"{f.stem}-{number}{f.suffix}").exists() for f in present):
        number += 1
    for f in present:
        f.rename(older / f"{f.stem}-{number}{f.suffix}")


def write_documents(spec: dict, outdir: Path) -> tuple[Path, Path]:
    """Write the paper and the answers. Earlier files of the same name are kept in 'older'."""
    # Keep letters, numbers and combining marks, so Hindi and other scripts stay readable.
    kept = "".join(c if c == "_" or unicodedata.category(c)[0] in "LMN" else " " for c in spec["course"].lower())
    slug = "-".join(kept.split()).strip("-_")[:60] or "course"
    outdir.mkdir(parents=True, exist_ok=True)
    paper, answers = outdir / f"{slug}-question-papers.docx", outdir / f"{slug}-answer-key.docx"
    _set_aside([paper, answers])
    _write_docx(paper, _body(spec, with_answers=False))
    _write_docx(answers, _body(spec, with_answers=True))
    return paper, answers


# ---------------------------------------------------------------- PDF

def find_converters() -> tuple[str | None, str | None]:
    """Locate LibreOffice, and PowerShell for driving Microsoft Word on Windows."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        usual = [Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")]
        usual += [Path(os.environ[v]) / "LibreOffice" / "program" / "soffice.exe"
                  for v in ("ProgramFiles", "ProgramFiles(x86)") if v in os.environ]
        soffice = next((str(p) for p in usual if p.is_file()), None)
    powershell = shutil.which("powershell") if os.name == "nt" else None
    return soffice, powershell


# Paths travel in environment variables so a file name is never read as PowerShell code.
WORD_SCRIPT = """
$ErrorActionPreference = 'Stop'
$word = New-Object -ComObject Word.Application
try {
  $word.DisplayAlerts = 0
  $doc = $word.Documents.Open($env:EXAM_DOCX, $false, $true)
  $doc.ExportAsFixedFormat($env:EXAM_PDF, 17)
  $doc.Close($false)
} finally {
  if ($word.Documents.Count -eq 0) { $word.Quit() }
}
"""


def convert_to_pdf(docx: Path, soffice: str | None, powershell: str | None) -> Path:
    """Make a PDF beside the Word file with LibreOffice, else with Microsoft Word."""
    docx = docx.resolve()
    pdf = docx.with_suffix(".pdf")
    attempts = []
    if soffice:
        attempts.append(([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(docx.parent), str(docx)], None))
    if powershell:
        env = {**os.environ, "EXAM_DOCX": str(docx), "EXAM_PDF": str(pdf)}
        attempts.append(([powershell, "-NoProfile", "-NonInteractive", "-Command", WORD_SCRIPT], env))
    for command, env in attempts:
        try:
            done = subprocess.run(command, env=env, capture_output=True, timeout=180, check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0 and pdf.is_file():
            return pdf
    raise PdfError(
        f"no PDF made for {docx.name}: this needs a working LibreOffice, or Microsoft Word on Windows. "
        "The Word file is ready; you can also use 'Save as PDF' in your editor."
    )


# ---------------------------------------------------------------- command line

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("spec", type=Path, nargs="+")
    parser.add_argument("--outdir", type=Path, default=Path("."))
    parser.add_argument("--pdf", action="store_true", help="also make PDF copies")
    args = parser.parse_args(argv)
    try:
        spec = merge([json.loads(path.read_text(encoding="utf-8-sig")) for path in args.spec])
    except (OSError, ValueError, RecursionError) as error:
        print(f"Cannot read the spec: {error}", file=sys.stderr)
        return 2
    problems = validate(spec)
    if problems:
        print("Fix these, then run again. No file was written.", *problems, sep="\n- ", file=sys.stderr)
        return 2
    try:
        files = write_documents(spec, args.outdir)
    except OSError as error:
        print(f"Could not write the Word files (close them if they are open): {error}", file=sys.stderr)
        return 2
    for path in files:
        print(f"Wrote {path}")
    mix = difficulty_mix(spec)
    print(f"Sets: {len(spec['sets'])}. Questions: {len(_questions(spec))}. Mix: " + ", ".join(f"{level} {mix[level]}%" for level in LEVELS))
    if args.pdf:
        soffice, powershell = find_converters()
        try:
            for path in files:
                print(f"Wrote {convert_to_pdf(path, soffice, powershell)}")
        except PdfError as error:
            print(error, file=sys.stderr)
            return 3
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
