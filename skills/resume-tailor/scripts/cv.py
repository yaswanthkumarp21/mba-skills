"""Read, tailor and build CVs without breaking their layout or adding facts.

    python cv.py read  CV.docx [more files] [--json units.json]     list every line with an id
    python cv.py apply CV.docx plan.json --out New.docx [--rules format.json] [--check]
    python cv.py build plan.json --out New.docx [--check]           clean one-page CV when there is no Word file

PROBLEM lines stop the output (exit 1). CHECK lines need a look. See references/plan-format.md.
"""
import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

try:
    import docx
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
except ImportError:
    sys.exit("PROBLEM: python-docx is missing. Run: python -m pip install python-docx pymupdf")

BULLET = r"^[\u2022\u25cf\u25aa\u2023\u00b7*-]\s+"
BOX = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
HEADINGS = re.compile(
    r"^(professional |career |executive |work |academic |key |core |relevant )?(summary|profile|objective|experience|employment|internships?|"
    r"education|qualifications?|skills|projects?|certifications?|publications?|achievements?|awards?|honou?rs|positions? of responsibility|"
    r"leadership|extra-?curriculars?( activities)?|co-?curriculars?( activities)?|volunteering|interests|hobbies|languages|highlights|competencies)"
    r"( (experience|and .*|& .*))?:?$", re.I)
DATE = re.compile(r"^\W*((jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\W*\d{0,2}\W*)?(19|20)\d{2}\W*((to|[-\u2013\u2014])?\W*(present|now|((jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\W*)?(19|20)?\d{2}))?\W*$", re.I)
TAIL = re.compile(r"(?:\t+|\s{3,})\S.*$")
# verbs that claim ownership: allowed only when the evidence itself says so
OWNERSHIP = {"led", "lead", "headed", "head", "spearheaded", "directed", "owned", "managed", "founded", "co-founded", "launched", "established",
             "supervised", "chaired", "pioneered", "orchestrated", "championed", "oversaw", "drove"}
SAME_RANK = {"led": {"leading", "headed", "captained"}, "headed": {"led"}, "managed": {"manage", "managing", "led", "headed"}, "lead": {"led", "leading"}}
WEAK = ("responsible for", "worked on", "helped", "assisted in", "involved in", "participated in", "tasked with", "was part of", "duties")
NUMBER_WORDS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                             "sixteen seventeen eighteen nineteen twenty".split())}
NUMBER_WORDS.update({w: str(10 * i) for i, w in enumerate("thirty forty fifty sixty seventy eighty ninety".split(), 3)})
# a new word from one of these groups is a new claim, unless the evidence has a word of the same group
CLAIMS = [re.compile(r"\b(" + g + r")\b", re.I) for g in (
    r"grow(s|n|ing|th)?|grew|increas\w*|rais(e|es|ed|ing)|boost\w*|lift(s|ed|ing)?|scaled",
    r"reduc\w+|cut(s|ting)?|lower(s|ed|ing)|decreas\w+|halv\w+|sav(es|ed|ing|ings)|fewer",
    r"doubl\w+|tripl\w+|quadrupl\w+|tenfold",
    r"improv\w+|enhanc\w+|strengthen\w*|optimi[sz]\w+|streamlin\w+",
    r"adopt\w*|implement\w+|rolled out|deployed",
    r"achiev\w+|exceed\w+|surpass\w+|won|winning|secured|generat\w+|successful\w*",
    r"led|lead(s|ing)?|head(ed|ing)|manag(e|ed|ing)|supervis\w+|oversaw|overseeing|owned|spearhead\w+|directed|captain\w*",
    r"teams?|members?|staff|committee|joiners",
    r"single-?handed\w*|independently|solely|end-to-end|company-?wide|nation-?wide")]
TOOLS = re.compile(r"\b(power ?bi|tableau|sql|python|sap|salesforce|vba|macros?|spss|stata|matlab|jira|figma|advanced excel)\b", re.I)
HELPER = re.compile(r"\b(assist\w*|help\w*|shadow\w*|participat\w+)\b", re.I)
STOP = set("a an the and or of for in on to by with from at as is was were be been using via per across into over under its their our this that which who "
           "through between within after before than while also both each all more most new key".split())
NUM = re.compile(r"(?<![A-Za-z\d.])(\d[\d,]*(?:\.\d+)?)\s*(%|per\s?cent\b|x\b)?", re.I)


# ---------- reading ----------

def text_of(p):
    out = []
    for n in p.iter():
        if n.tag == qn("w:t"):
            out.append(n.text or "")
        elif n.tag == qn("w:tab") and n.getparent().tag == qn("w:r"):
            out.append("\t")
        elif n.tag in (qn("w:br"), qn("w:cr")):
            out.append(" ")
    return "".join(out)


def is_bold(run):
    pr = run.find(qn("w:rPr"))
    b = pr.find(qn("w:b")) if pr is not None else None
    return b is not None and b.get(qn("w:val")) not in ("0", "false")


def bold_phrases(p):
    out, buf = [], ""
    for r in p.iter(qn("w:r")):
        t = "".join(x.text or "" for x in r.iter(qn("w:t")))
        if is_bold(r):
            buf += t
        elif t.strip() or not buf:
            if buf.strip():
                out.append(buf.strip())
            buf = ""
        else:
            buf += t
    if buf.strip():
        out.append(buf.strip())
    return out


def squeeze(t):
    return re.sub(r"\s+", " ", t).strip()


class CV:
    """Every non-empty paragraph of a Word CV, in reading order, as units U1, U2..."""

    def __init__(self, path):
        self.path = Path(path)
        try:
            self.doc = docx.Document(str(path))
        except Exception as err:
            sys.exit(f"PROBLEM: cannot open {path} as a Word .docx file ({type(err).__name__}). Save an old .doc or a Google Doc as .docx first.")
        self.units, self.side = [], []
        section = ""
        styles = {s.style_id: s.name for s in self.doc.styles}
        for p in self.doc.element.body.iter(qn("w:p")):
            up = [a.tag for a in p.iterancestors()]
            if BOX + "Fallback" in up or p.find(".//" + qn("w:txbxContent")) is not None:
                continue
            raw = text_of(p)
            if not raw.strip():
                continue
            ppr = p.find(qn("w:pPr"))
            style = ""
            bullet = False
            if ppr is not None:
                bullet = ppr.find(qn("w:numPr")) is not None
                st = ppr.find(qn("w:pStyle"))
                style = styles.get(st.get(qn("w:val")), "") if st is not None else ""
            bullet = bullet or "list" in style.lower() or bool(re.match(r"\s*[\u2022\u25cf\u25aa\u2023\u00b7\u2013*-]\s+", raw))
            clean = squeeze(raw)
            lead = squeeze(re.split(r"\s{3,}|\t", raw.strip())[0])
            letters = [c for c in lead if c.isalpha()]
            caps = letters and sum(c.isupper() for c in letters) / len(letters) > 0.85 and len(letters) > 4
            heading = not bullet and len(lead) < 70 and (style.lower().startswith("heading") or HEADINGS.match(lead) and not self._labelled(p)
                                                          or caps and not re.search(r"\d", lead) and self._alone(p) and (self.units or HEADINGS.match(lead)))
            if heading:
                section = lead
            kind = "heading" if heading else "bullet" if bullet else "date" if DATE.match(clean) else "text"
            self.units.append({"id": f"U{len(self.units) + 1}", "kind": kind, "section": section, "text": clean, "raw": raw,
                               "bold": bold_phrases(p), "p": p})
        seen = set()
        for s in self.doc.sections:
            for part in (s.header, s.first_page_header, s.footer, s.first_page_footer):
                if part.is_linked_to_previous:  # reading a missing one would create it and shift the page
                    continue
                for p in part._element.iter(qn("w:p")):
                    t = squeeze(text_of(p)) if not any(a.tag == BOX + "Fallback" for a in p.iterancestors()) else ""
                    if t and t not in seen:
                        seen.add(t)
                        self.side.append(t)
        self.by_id = {u["id"]: u for u in self.units}

    @staticmethod
    def _alone(p):
        """True when the paragraph is not one of several filled cells in a table row."""
        cell = next((a for a in p.iterancestors() if a.tag == qn("w:tc")), None)
        if cell is not None and sum(1 for x in cell.iter(qn("w:p")) if text_of(x).strip()) >= 4:
            return True  # a whole column of a two-column layout: headings inside it count
        row = next((a for a in p.iterancestors() if a.tag == qn("w:tr")), None)
        return row is None or sum(1 for c in row.findall(qn("w:tc")) if text_of(c).strip()) == 1

    @classmethod
    def _labelled(cls, p):
        return not cls._alone(p)


def read_any(path):
    """Lines of a docx, pdf, txt or md file."""
    path = Path(path)
    if not path.is_file():
        sys.exit(f"PROBLEM: {path} not found")
    if path.suffix.lower() == ".docx":
        cv = CV(path)
        return cv, cv.side + [u["text"] for u in cv.units]
    if path.suffix.lower() == ".pdf":
        import pymupdf
        with pymupdf.open(path) as d:
            lines = [squeeze(x) for pg in d for x in pg.get_text(sort=True).splitlines()]
        lines = [x for x in lines if x]
        if sum(map(len, lines)) < 200:
            print("CHECK: almost no text in this PDF. It is a scan: read it as an image, or ask for the Word file.")
        return None, lines
    return None, [squeeze(x) for x in path.read_text(encoding="utf-8-sig", errors="replace").splitlines() if x.strip()]


# ---------- facts ----------

def numbers(text):
    text = re.sub(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", lambda m: NUMBER_WORDS[m.group(1).lower()], text, flags=re.I)
    out = []
    for m in NUM.finditer(text):
        v = m.group(1).replace(",", "")
        v = (v.rstrip("0").rstrip(".") if "." in v else v).lstrip("0") or "0"
        u = (m.group(2) or "").lower()
        out.append((v, "%" if u.startswith(("%", "per")) else u))
    return out


def stem(w):
    w = re.sub(r"['\u2019]s$", "", w.lower())
    for end in ("isations", "izations", "isation", "ization", "ations", "ation", "ising", "izing", "ised", "ized", "ise", "ize", "ments", "ment", "ings", "ing", "ies", "ied", "ers", "er", "ed", "es", "s", "e", "y"):
        if w.endswith(end) and len(w) - len(end) >= 3:
            w = w[:-len(end)]
            break
    return w.rstrip("e") if len(w) > 3 else w


def words(text):
    return re.findall(r"[A-Za-z][A-Za-z&+#'\u2019.]*[A-Za-z+#]|[A-Za-z]", text)


def has(term, text):
    """True when a JD term is in the text, ignoring case and simple word endings."""
    want = [stem(w) for w in re.findall(r"[\w&+#]+", term)]
    have = [stem(w) for w in re.findall(r"[\w&+#]+", text)]
    n = len(want)
    return n > 0 and any(have[i:i + n] == want for i in range(len(have) - n + 1))


class Report:
    def __init__(self):
        self.problems, self.checks = [], []

    def problem(self, m):
        self.problems.append(m)

    def check(self, m):
        self.checks.append(m)

    def show(self):
        for m in dict.fromkeys(self.checks):
            print("CHECK:", m)
        for m in dict.fromkeys(self.problems):
            print("PROBLEM:", m)
        if self.problems:
            print(f"{len(set(self.problems))} problem(s). Nothing written.")
            sys.exit(1)


def fact_gate(rep, where, new, evidence, terms=(), equivalent=None, strict=False, listed=""):
    """Numbers, names, ownership verbs and JD terms in `new` must be in `evidence`."""
    known = numbers(evidence)
    values = {v for v, _ in known}
    for v, u in numbers(new):
        if v not in values:
            rep.problem(f"{where}: number '{v}{u}' is not in the evidence")
        elif u and (v, u) not in known:
            rep.problem(f"{where}: '{v}{u}' has a different unit in the evidence")
    low = {stem(w) for w in words(evidence)}
    flat = re.sub(r"\W", "", evidence).lower()
    fresh = []
    content = [w for w in words(new) if w.lower() not in STOP]
    titled = len(content) > 1 and sum(w[0].isupper() for w in content) / len(content) > 0.7  # a Title Case line: capitals are not names
    for m in re.finditer(r"[A-Za-z][\w&+#.\u2019']*[\w+#]|[A-Za-z]", new):
        w = m.group(0)
        start = m.start() == 0 or new[:m.start()].rstrip().endswith((":", "\u2013", "|"))
        if stem(w) in low or w.lower() in STOP or w.lower() in NUMBER_WORDS or re.sub(r"\W", "", w).lower() in flat and len(w) > 3:
            continue
        if strict or (w[0].isupper() and not start and not titled) or sum(c.isupper() for c in w) > 1:
            rep.problem(f"{where}: name or term '{w}' is not in the evidence")
        else:
            fresh.append(w.lower())
    first = re.match(r"[A-Za-z-]+", new.split(":")[-1].strip() if ":" in new[:45] else new.strip())
    verb = first.group(0).lower() if first else ""
    ev_words = {w.lower() for w in re.findall(r"[A-Za-z-]+", evidence)}
    if verb in OWNERSHIP and verb not in ev_words and not SAME_RANK.get(verb, set()) & ev_words:
        rep.problem(f"{where}: '{first.group(0)}' claims more ownership than the evidence. Use the verb that is true, or get the student to confirm it")
    for group in CLAIMS:
        said_new = group.search(new)
        if said_new and not group.search(evidence):
            rep.problem(f"{where}: '{said_new.group(0)}' is a new claim of a result, role or scale that the evidence does not show. "
                        "Remove it, or ask the student whether it happened")
    for m in TOOLS.finditer(new):
        if re.sub(r"\W", "", m.group(0)).lower().rstrip("s") not in flat:
            rep.problem(f"{where}: tool '{m.group(0)}' is not in the evidence")
    if where.startswith("edit ") and HELPER.search(evidence) and not HELPER.search(new):
        rep.problem(f"{where}: the evidence says the student assisted, helped or took part, and the new line drops that. Keep it")
    equivalent = equivalent or {}
    for t, basis in equivalent.items():
        if squeeze(str(basis)).lower() not in squeeze(evidence).lower():
            rep.problem(f"{where}: equivalent for '{t}' quotes '{basis}', which is not in the evidence")
    for t in terms:
        if has(t, new) and not has(t, evidence) and not has(t, listed) and t.lower() not in {k.lower() for k in equivalent}:
            rep.problem(f"{where}: JD term '{t}' has no evidence. Remove it, or show what it rests on in 'equivalent'")
    if fresh:
        rep.check(f"{where}: new words {', '.join(dict.fromkeys(fresh))}: make sure each is only a rewording")


# ---------- plan ----------

PLAN = {"company", "role", "family", "mode", "requirements", "edits", "insert", "drop", "order", "pool", "confirmed", "gaps", "defend", "cv", "source_files"}
FAMILIES = {"consulting", "finance", "marketing", "sales", "strategy", "general management", "operations", "product", "analytics", "technology consulting", "hr", "other"}
ITEM = {"edits": ({"id", "text", "bold", "evidence", "why", "use_case", "equivalent"}, {"id"}),
        "insert": ({"after", "text", "bold", "evidence", "why", "use_case", "equivalent"}, {"after", "text", "evidence"}),
        "pool": ({"id", "text", "section", "approved"}, {"id", "text"}),
        "confirmed": ({"id", "text"}, {"id", "text"}),
        "requirements": ({"need", "kind", "terms", "match", "evidence", "note"}, {"need", "kind", "match"}),
        "gaps": ({"need", "say"}, {"need", "say"}),
        "defend": ({"line", "question", "answer"}, {"line", "question"})}


def load_plan(path, rep):
    try:
        plan = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as err:
        sys.exit(f"PROBLEM: cannot read {path}: {err}")
    if not isinstance(plan, dict):
        sys.exit("PROBLEM: the plan must be one JSON object")
    for k in sorted(set(plan) - PLAN):
        rep.problem(f"unknown field '{k}'")
    for k in ("company", "role"):
        if not isinstance(plan.get(k), str) or not plan[k].strip():
            rep.problem(f"'{k}' must be text")
    if plan.get("family") not in FAMILIES:
        rep.problem(f"family must be one of {', '.join(sorted(FAMILIES))}")
    if plan.get("mode") not in ("approved", "free"):
        rep.problem("mode must be 'approved' (wording locked) or 'free'")
    for k, (allowed, need) in ITEM.items():
        v = plan.setdefault(k, [])
        if not isinstance(v, list) or not all(isinstance(x, dict) for x in v):
            rep.problem(f"'{k}' must be a list of objects")
            plan[k] = []
            continue
        for i, x in enumerate(v, 1):
            for extra in sorted(set(x) - allowed):
                rep.problem(f"{k} {i}: unknown field '{extra}'")
            for miss in sorted(n for n in need if x.get(n) in (None, "", [])):
                rep.problem(f"{k} {i}: missing {miss}")
            for f in ("text", "id", "after", "need", "why", "use_case", "say", "question"):
                if f in x and not isinstance(x[f], str):
                    rep.problem(f"{k} {i}: {f} must be text")
            for f in ("bold", "evidence", "terms"):
                if f in x and (not isinstance(x[f], list) or not all(isinstance(y, str) for y in x[f])):
                    rep.problem(f"{k} {i}: {f} must be a list of texts")
            if not isinstance(x.get("equivalent", {}), dict):
                rep.problem(f"{k} {i}: equivalent must be an object")
    for k in ("drop",):
        if not isinstance(plan.setdefault(k, []), list) or not all(isinstance(x, str) for x in plan[k]):
            rep.problem(f"'{k}' must be a list of ids")
    if not isinstance(plan.setdefault("order", []), list) or not all(isinstance(x, list) and all(isinstance(y, str) for y in x) for x in plan["order"]):
        rep.problem("'order' must be a list of id lists")
    for i, r in enumerate(plan["requirements"], 1):
        if r.get("kind") not in ("must", "nice"):
            rep.problem(f"requirements {i}: kind must be must or nice")
        if r.get("match") not in ("direct", "transferable", "gap"):
            rep.problem(f"requirements {i}: match must be direct, transferable or gap")
        if r.get("match") in ("direct", "transferable") and not r.get("evidence"):
            rep.problem(f"requirements {i}: '{r.get('need')}' is marked {r.get('match')} but names no evidence")
    gaps = {g.get("need") for g in plan["gaps"]}
    for r in plan["requirements"]:
        if r.get("kind") == "must" and r.get("match") == "gap" and r.get("need") not in gaps:
            rep.problem(f"must-have '{r.get('need')}' is a gap: add it to 'gaps' with what the student should say")
    if rep.problems:
        rep.show()
    return plan


def style_checks(rep, where, new, rule, changed=True):
    say = rep.problem if changed else rep.check
    if rule.get("no_full_stop") and new.rstrip().endswith("."):
        say(f"{where}: ends with a full stop")
    if rule.get("max_chars") and len(new) > rule["max_chars"]:
        say(f"{where}: {len(new)} characters, limit {rule['max_chars']}")
    if changed:
        body = new.split(":", 1)[1].strip() if ":" in new[:45] else new.strip()
        for w in WEAK:
            if body.lower().startswith(w):
                rep.check(f"{where}: starts with '{w}'; open with the action itself")
        if re.search(r"\b(I|my|me|we|our)\b", new):
            rep.check(f"{where}: uses I, my or we")
        if re.search(r"\[[^\]]*\]|\bXX+\b|_{3,}|\bTBD\b|lorem", new, re.I):
            rep.problem(f"{where}: still has a placeholder")


def prose(u):
    """Plain lines that may be reworded: highlights at the top, summary, skills, or a full sentence."""
    summary = re.search(r"summary|profile|objective|skill|competenc|highlight|tools", u["section"], re.I)
    if u["section"] and not summary and len(u["text"]) <= 100 and re.search(r"\b(19|20)\d{2}\b", u["text"]):
        return False  # a job title, degree or project heading line
    return u["section"] == "" or len(u["text"]) > 60 or bool(re.search(r"summary|profile|objective|skill|competenc|highlight|tools", u["section"], re.I))


def rule_for(rules, section):
    base = {k: v for k, v in rules.items() if k != "sections"}
    for s in rules.get("sections", []):
        if re.search(s["match"], section or "", re.I):
            return {**base, **s}
    return base


# ---------- editing ----------

def write_text(unit, new, bold):
    """Put new text in a paragraph, keeping its own fonts and any date pushed to the right."""
    p = unit["p"]
    runs = [r for r in p.iter(qn("w:r")) if r.find(qn("w:t")) is not None or r.find(qn("w:tab")) is not None]
    tail = TAIL.search(unit["raw"].rstrip())
    keep = len(unit["raw"].rstrip()) - tail.start() if tail and tail.start() > 0 else 0
    size = Counter()
    for r in runs:
        size[id(r)] = len("".join(t.text or "" for t in r.iter(qn("w:t"))).strip())
    plain = [r for r in runs if not is_bold(r)] or runs
    base = max(plain, key=lambda r: size[id(r)])
    label = next((r for r in runs if is_bold(r)), None)
    parts = []
    if bold:
        pat = "|".join(re.escape(b) for b in sorted(bold, key=len, reverse=True))
        at = 0
        for m in re.finditer(pat, new):
            parts += [(new[at:m.start()], False), (m.group(0), True)]
            at = m.end()
        parts.append((new[at:], False))
    else:
        parts = [(new, False)]
    if keep:
        parts.append((unit["raw"].rstrip()[-keep:], None))
    anchor = runs[0]
    parent = anchor.getparent()
    while parent.tag != qn("w:p"):
        anchor, parent = parent, parent.getparent()
    lead = re.match(r"\s*[\u2022\u25cf\u25aa\u2023\u00b7*-]\s+", unit["raw"])
    if lead:
        parts.insert(0, (lead.group(0), False))
    for t, b in parts:
        if not t:
            continue
        r = docx.oxml.OxmlElement("w:r")
        src = label if b and label is not None else base
        pr = src.find(qn("w:rPr"))
        if pr is not None:
            r.append(copy.deepcopy(pr))
        if b is not None:
            pr = r.find(qn("w:rPr"))
            for tag in ("w:b", "w:bCs"):
                for old in pr.findall(qn(tag)) if pr is not None else []:
                    pr.remove(old)
            if b:
                docx.text.run.Run(r, None).bold = True
            elif all(is_bold(x) for x in runs) and not bold:
                docx.text.run.Run(r, None).bold = True
        for piece in re.split(r"(\t)", t):
            if piece == "\t":
                r.append(docx.oxml.OxmlElement("w:tab"))
            elif piece:
                n = docx.oxml.OxmlElement("w:t")
                n.text = piece
                n.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                r.append(n)
        anchor.addprevious(r)
    for r in runs:
        r.getparent().remove(r)
    for h in p.findall(qn("w:hyperlink")):
        if not text_of(h):
            p.remove(h)
    alt = next((a for a in p.iterancestors() if a.tag == BOX + "AlternateContent"), None)
    if alt is not None:
        for f in alt.findall(BOX + "Fallback"):
            alt.remove(f)
    return bool(keep)


def partner_dates(p):
    """The date paragraphs beside a list of bullets in the same table row, matched one to one."""
    cell = p.getparent()
    if cell.tag != qn("w:tc"):
        return {}
    mine = [x for x in cell.findall(qn("w:p")) if text_of(x).strip()]
    out = {}
    for other in cell.getparent().findall(qn("w:tc")):
        if other is cell:
            continue
        theirs = [x for x in other.findall(qn("w:p")) if text_of(x).strip()]
        if len(theirs) == len(mine) and all(DATE.match(squeeze(text_of(x))) for x in theirs):
            for a, b in zip(mine, theirs):
                out.setdefault(id(a), []).append(b)
    return out


def movable(items):
    """What to move so that these bullets change places: the paragraphs, or their table rows when each has its own row."""
    if all(p.getparent() is items[0].getparent() for p in items):
        return items
    rows = [next((a for a in p.iterancestors() if a.tag == qn("w:tr")), None) for p in items]
    if None in rows or any(x.getparent() is not rows[0].getparent() for x in rows) or any(a is b for i, a in enumerate(rows) for b in rows[:i]):
        return None
    for p, row in zip(items, rows):
        filled = [x for x in row.iter(qn("w:p")) if text_of(x).strip()]
        if any(x is not p and not DATE.match(squeeze(text_of(x))) for x in filled) or row.find(".//" + qn("w:vMerge")) is not None:
            return None
    return rows


def swap_order(items):
    """Put paragraphs (given in their new order) into the places they hold now."""
    now = sorted(items, key=lambda p: list(p.getparent()).index(p))
    marks = []
    for p in now:
        m = docx.oxml.OxmlElement("w:p")
        p.addprevious(m)
        marks.append(m)
    for m, p in zip(marks, items):
        m.addprevious(p)
        m.getparent().remove(m)


def remove_par(p):
    cell = p.getparent()
    if cell is None:
        return
    if cell.tag != qn("w:tc") or len(cell.findall(qn("w:p"))) > 1:
        cell.remove(p)
        return
    for r in list(p):
        if r.tag != qn("w:pPr"):
            p.remove(r)
    ppr = p.find(qn("w:pPr"))
    if ppr is not None and ppr.find(qn("w:numPr")) is not None:
        ppr.remove(ppr.find(qn("w:numPr")))


def tidy(tr):
    """After drops: remove a row with nothing but its label left, and a table with no rows left."""
    cells = tr.findall(qn("w:tc"))
    filled = [c for c in cells if text_of(c).strip()]
    if len(cells) > 1 and len(filled) <= 1 or not filled:
        tbl = tr.getparent()
        tbl.remove(tr)
        if not tbl.findall(qn("w:tr")):
            nxt = tbl.getnext()
            if nxt is not None and nxt.tag == qn("w:p") and not text_of(nxt).strip() and nxt.getnext() is not None and nxt.getnext().tag != qn("w:sectPr"):
                tbl.getparent().remove(nxt)
            tbl.getparent().remove(tbl)


def apply(a):
    rep = Report()
    cv = CV(a.cv)
    plan = load_plan(a.plan, rep)
    rules = load_rules(a.rules)
    terms = [t for r in plan["requirements"] for t in r.get("terms", [])]
    pool = {x["id"]: x for x in plan["pool"]}
    said = {x["id"]: x["text"] for x in plan["confirmed"]}
    locked = plan["mode"] == "approved"
    if set(pool) & set(said) or (set(pool) | set(said)) & set(cv.by_id):
        rep.problem("ids in pool, confirmed and the CV must all be different")
    approved = {squeeze(x["text"]) for x in plan["pool"] if x.get("approved") is True} | {u["text"] for u in cv.units}

    def evidence(where, ids, own=""):
        out = [own]
        for i in ids:
            if i in cv.by_id:
                out.append(cv.by_id[i]["text"])
            elif i in pool:
                out.append(pool[i]["text"])
            elif i in said:
                out.append(said[i])
            else:
                rep.problem(f"{where}: evidence '{i}' does not exist")
        return " ; ".join(out)

    changes, touched, moved_ids = [], set(), set()
    skills = " ; ".join(u["text"] for u in cv.units if u["kind"] != "heading" and re.search(r"skill|competenc|tools", u["section"], re.I))
    for e in plan["edits"]:
        u = cv.by_id.get(e["id"])
        where = f"edit {e['id']}"
        if not u:
            rep.problem(f"{where}: no such line")
            continue
        if e["id"] in touched:
            rep.problem(f"{where}: edited twice")
        touched.add(e["id"])
        if u["kind"] in ("heading", "date"):
            rep.problem(f"{where}: section headings and dates are not edited")
            continue
        sectioned = any(x["kind"] == "heading" for x in cv.units)
        if u["kind"] == "text" and (not prose(u) or not sectioned and (len(u["text"]) <= 60 or re.search(r"\b(19|20)\d{2}\b", u["text"]))):
            rep.problem(f"{where}: employers, job titles, degrees, scores and labels are not edited")
            continue
        tail = TAIL.search(u["raw"].rstrip())
        old = squeeze(u["raw"].rstrip()[:tail.start()]) if tail and tail.start() > 0 else u["text"]
        old = re.sub(r"^[\u2022\u25cf\u25aa\u2023\u00b7*-]\s+", "", old)
        new = squeeze(e.get("text", old))
        rule = rule_for(rules, u["section"])
        if new != old:
            if not e.get("why"):
                rep.problem(f"{where}: say why in 'why'")
            if u["kind"] == "bullet" and not e.get("use_case"):
                rep.problem(f"{where}: name the 'use_case' the line now shows")
            ev = evidence(where, e.get("evidence", []), old)
            fact_gate(rep, where, new, ev, terms, e.get("equivalent"), listed=skills)
            if (locked and not rule.get("free") or rule.get("locked")) and new not in approved:
                rep.problem(f"{where}: wording is locked ({'approved mode' if locked else rule['match']}). Use an approved line from the pool, or free mode")
            if u["kind"] == "bullet":
                style_checks(rep, where, new, rule)
            lost = [v for v in numbers(old) if v not in numbers(new)]
            if lost:
                rep.check(f"{where}: drops the number {', '.join(v + x for v, x in lost)} from the old line")
        bold = e.get("bold", [b for b in u["bold"] if b in new])
        for b in bold:
            if b not in new:
                rep.problem(f"{where}: bold phrase '{b}' is not in the line")
        if "bold" in e and rule.get("bold_max") is not None and len(bold) > rule["bold_max"]:
            rep.problem(f"{where}: {len(bold)} bold phrases, limit {rule['bold_max']}")
        if new != old or bold != u["bold"]:
            changes.append({"kind": "edit", "unit": u, "old": old, "new": new, "bold": bold, "plan": e, "approval": new != old and new not in approved and not rule.get("free")})
    for e in plan["insert"]:
        u = cv.by_id.get(e["after"])
        where = f"insert after {e['after']}"
        if not u or u["kind"] != "bullet":
            rep.problem(f"{where}: 'after' must be a bullet that exists")
            continue
        new, rule = squeeze(e["text"]), rule_for(rules, u["section"])
        fact_gate(rep, where, new, evidence(where, e["evidence"]), terms, e.get("equivalent"), listed=skills)
        style_checks(rep, where, new, rule)
        if partner_dates(u["p"]):
            rep.problem(f"{where}: this list has a date beside every line; replace a line instead of adding one")
        if (locked or rule.get("locked")) and new not in approved:
            rep.problem(f"{where}: wording is locked. Use an approved line from the pool")
        for i in e["evidence"]:
            sec = pool.get(i, {}).get("section") or cv.by_id.get(i, {}).get("section")
            if sec and squeeze(sec).lower() != u["section"].lower():
                rep.check(f"{where}: evidence comes from '{sec}' but the line goes under '{u['section']}'")
        changes.append({"kind": "insert", "unit": u, "old": "", "new": new, "bold": e.get("bold", []), "plan": e, "approval": new not in approved})
    for i in plan["drop"]:
        u = cv.by_id.get(i)
        if not u:
            rep.problem(f"drop {i}: no such line")
        elif i in touched:
            rep.problem(f"drop {i}: also edited")
        elif u["kind"] != "bullet" and len(u["text"]) <= 60:
            rep.problem(f"drop {i}: only bullets can be dropped, this is a {u['kind']}")
        else:
            changes.append({"kind": "drop", "unit": u, "old": u["text"], "new": "", "plan": {}, "approval": False})
    for ids in plan["order"]:
        us = [cv.by_id.get(i) for i in ids]
        if None in us or len(set(ids)) != len(ids) or len(ids) < 2:
            rep.problem(f"order {ids}: ids must exist, be different, and number two or more")
        elif any(u["kind"] != "bullet" or u["section"] != us[0]["section"] for u in us) or not movable([u["p"] for u in us]):
            rep.problem(f"order {ids}: only bullets of the same list can be reordered")
        elif any(x["kind"] not in ("bullet", "date") for x in
                 cv.units[min(cv.units.index(u) for u in us):max(cv.units.index(u) for u in us) + 1]):
            rep.problem(f"order {ids}: other text sits between these lines, so they belong to different jobs or projects")
        elif set(ids) & (moved_ids | set(plan["drop"])):
            rep.problem(f"order {ids}: a line is moved twice or also dropped")
        else:
            moved_ids |= set(ids)
            changes.append({"kind": "order", "unit": us[0], "old": " / ".join(i for i in ids), "new": "", "items": us, "plan": {}, "approval": False})
    if not changes:
        rep.problem("the plan changes nothing")
    for r in plan["requirements"]:
        evidence(f"requirement '{r['need']}'", r.get("evidence", []))

    before = " \n ".join(u["text"] for u in cv.units)
    count, bolds = Counter(u["section"] for u in cv.units if u["kind"] == "bullet"), {}
    for c in changes:
        if c["kind"] in ("insert", "drop"):
            count[c["unit"]["section"]] += 1 if c["kind"] == "insert" else -1
    for sec, n in count.items():
        limit = rule_for(rules, sec).get("max_bullets")
        if limit and n > limit:
            (rep.problem if any(c["kind"] == "insert" and c["unit"]["section"] == sec for c in changes) else rep.check)(f"section '{sec}': {n} bullets, limit {limit}")
        if n == 0:
            rep.check(f"section '{sec}' would have no bullets left")
    dropped = set(plan["drop"])
    edited = {c["unit"]["id"]: c["new"] for c in changes if c["kind"] == "edit"}
    final = [edited.get(u["id"], u["text"]) for u in cv.units if u["id"] not in dropped]
    final += [c["new"] for c in changes if c["kind"] == "insert"]
    lines = Counter(t.lower() for t in final if len(t) > 40)
    for t, n in lines.items():
        if n > 1:
            rep.problem(f"the same line appears {n} times: '{t[:60]}...'")
    starts = Counter(m.group(0).lower() for u in cv.units if u["kind"] == "bullet" and u["id"] not in dropped for m in [re.match(r"[A-Za-z]+", edited.get(u["id"], u["text"]))] if m)
    for w, n in starts.items():
        if n > 3 and any(v.lower().startswith(w) for v in edited.values()):
            rep.check(f"{n} lines start with '{w.capitalize()}'")
    if rules:
        for u in cv.units:
            if u["kind"] == "bullet" and u["id"] not in edited and u["id"] not in dropped:
                style_checks(rep, u["id"], u["text"], rule_for(rules, u["section"]), changed=False)
    after = " \n ".join(final)
    keys = lambda t: {stem(w) for w in re.findall(r"[A-Za-z0-9]+", t) if w.lower() not in STOP}
    for c in changes:
        gone_top = c["kind"] == "drop" or c["kind"] == "edit" and c["unit"]["section"] == "" and c["new"] != c["old"]
        if gone_top and keys(c["old"]) and not any(keys(c["old"]) <= keys(t) for t in final):
            rep.check(f"'{c['old']}' is now nowhere in the CV. Keep it, or tell the student it was taken out")
    used = {i for x in plan["edits"] + plan["insert"] for i in x.get("evidence", [])}
    for i in sorted(used & set(said)):
        rep.check(f"'{said[i]}' rests only on chat. Keep it only if the student said it happened, not merely asked for it to be added")
    cover = coverage(plan, before, after)
    for x in cover:
        if x["before"] and not x["after"]:
            rep.check(f"your changes removed the only words that showed '{x['need']}' ({', '.join(x.get('terms') or [x['need']])})")
    rep.show()
    if a.check:
        print("OK: the plan passes.")
        print_cover(cover)
        return

    rows = set()
    for c in changes:
        if c["kind"] == "edit" and write_text(c["unit"], c["new"], c["bold"]):
            print(f"CHECK: {c['unit']['id']} has a date on the same line; look at its alignment in the preview")
    for c in changes:
        if c["kind"] == "order":
            items = [u["p"] for u in c["items"]]
            side = partner_dates(items[0])
            pairs = [side.get(id(p), []) for p in items]
            swap_order(movable(items))
            if all(pairs) and movable(items) is items:
                for col in zip(*pairs):
                    swap_order(list(col))
    for c in reversed([c for c in changes if c["kind"] == "insert"]):
        twin = copy.deepcopy(c["unit"]["p"])
        c["unit"]["p"].addnext(twin)
        write_text({"p": twin, "raw": text_of(twin)}, c["new"], c["bold"])
    gone = [(c["unit"]["p"], partner_dates(c["unit"]["p"]).get(id(c["unit"]["p"]), [])) for c in changes if c["kind"] == "drop"]
    for p, dates in gone:
        row = next((x for x in p.iterancestors() if x.tag == qn("w:tr")), None)
        for x in [p, *dates]:
            remove_par(x)
        if row is not None:
            rows.add(row)
    for row in rows:
        if row.getparent() is not None:
            tidy(row)
    out = Path(a.out).with_suffix(".docx")
    save(cv.doc, out, a.cv)
    edits = [(c["unit"]["id"], c["old"], c["new"]) for c in changes if c["kind"] == "edit" and c["new"] != c["old"]]
    pages, old_pages = preview([out, Path(a.cv)], out.with_suffix(""), edits)
    page_message(pages, old_pages, rules.get("one_page", True))
    write_report(out, plan, changes, cover, pages, rules)
    print_cover(cover)


def load_rules(path):
    if not path:
        return {}
    try:
        rules = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        for s in rules.get("sections", []):
            re.compile(s["match"])
        return rules
    except (OSError, ValueError, KeyError, AttributeError, re.error) as err:
        sys.exit(f"PROBLEM: cannot use rules file {path}: {err}")


def coverage(plan, before, after):
    """Which JD requirements a reader can find in the CV's own words, before and after."""
    rows = []
    for r in plan["requirements"]:
        t = r.get("terms") or [r["need"]]
        rows.append({**r, "before": any(has(x, before) for x in t), "after": any(has(x, after) for x in t)})
    return rows


def print_cover(rows):
    must = [r for r in rows if r["kind"] == "must"]
    if must:
        print(f"Must-haves visible in the CV's words: {sum(r['before'] for r in must)} of {len(must)} before, {sum(r['after'] for r in must)} after")
        for r in must:
            if not r["after"]:
                print(f"  not visible: {r['need']} ({r['match']})")


def save(doc, out, original=None):
    if original and out.resolve() == Path(original).resolve():
        sys.exit("PROBLEM: --out is the original CV. Choose another name.")
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc.save(str(out))
    except PermissionError:
        sys.exit(f"PROBLEM: {out} is open in Word. Close it and run again.")


# ---------- page check ----------

def to_pdf(files, folder):
    """Word (Windows) or LibreOffice turns the files into PDFs. Returns {file: pdf}."""
    done = {}
    jobs = []
    for i, f in enumerate(files):
        src = folder / f"in{i}.docx"
        shutil.copyfile(f, src)
        jobs.append((f, src, folder / f"in{i}.pdf"))
    if os.name == "nt":
        script = ("$ErrorActionPreference='Stop';$w=New-Object -ComObject Word.Application;try{$w.Visible=$false;$w.DisplayAlerts=0;"
                  "foreach($n in $env:CV_JOBS.Split('|')){$d=$w.Documents.Open($n,$false,$true,$false);"
                  "$d.ExportAsFixedFormat([IO.Path]::ChangeExtension($n,'.pdf'),17);$d.Close($false)}}finally{$w.Quit()}")
        try:
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, timeout=120,
                           env={**os.environ, "CV_JOBS": "|".join(str(j[1]) for j in jobs)})
        except (OSError, subprocess.TimeoutExpired):
            pass
    office = shutil.which("soffice") or shutil.which("libreoffice") or next(
        (p for p in ("/Applications/LibreOffice.app/Contents/MacOS/soffice", r"C:\Program Files\LibreOffice\program\soffice.exe") if Path(p).is_file()), None)
    for f, src, pdf in jobs:
        if not pdf.is_file() and office:
            subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(folder), str(src)], capture_output=True, timeout=120)
        if pdf.is_file():
            done[f] = pdf
    return done


def line_count(doc, text):
    """How many printed lines a piece of text takes, or 0 when it cannot be found."""
    want, found = re.sub(r"\s", "", text), []
    for page in doc:
        chars, rows = "", []
        for w in page.get_text("words"):
            chars += w[4]
            rows += [round(w[3])] * len(w[4])
        at = chars.find(want)
        while want and at >= 0:
            found.append(len(set(rows[at:at + len(want)])))
            at = chars.find(want, at + 1)
    return min(found, default=0)


def preview(files, stem_path, edits=()):
    """Page counts of the files; the first one also gets a PDF and a PNG preview."""
    try:
        import pymupdf
    except ImportError:
        return [None] * len(files)
    counts = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        pdfs = to_pdf(files, Path(tmp).resolve())
        if len(files) == 2 and all(f in pdfs for f in files):
            with pymupdf.open(pdfs[files[0]]) as new_doc, pymupdf.open(pdfs[files[1]]) as old_doc:
                for uid, old, new in edits:
                    n, was = line_count(new_doc, new), line_count(old_doc, old)
                    if n > max(was, 1):
                        print(f"CHECK: edit {uid} now takes {n} lines (was {was or 1}). Shorten it: '{new}'")
        for i, f in enumerate(files):
            if f not in pdfs:
                counts.append(None)
                continue
            with pymupdf.open(pdfs[f]) as d:
                counts.append(len(d))
                if i == 0:
                    d[0].get_pixmap(dpi=130).save(f"{stem_path}.png")
            if i == 1:
                with pymupdf.open(pdfs[f]) as d:
                    d[0].get_pixmap(dpi=130).save(f"{stem_path}-original.png")
            if i == 0:
                try:
                    shutil.copyfile(pdfs[f], f"{stem_path}.pdf")
                except PermissionError:
                    print(f"CHECK: {stem_path}.pdf is open; the old PDF was not replaced")
    return counts


def page_message(pages, old, one_page):
    if pages is None:
        print("CHECK: could not count pages (needs Word on Windows, or LibreOffice, and PyMuPDF). Open the file and make sure it is one page.")
    elif one_page and pages > 1:
        print(f"CHECK: {pages} pages{f' (the original had {old})' if old else ''}. Shorten or drop the weakest line and run again; do not shrink type or margins.")
    else:
        print(f"OK: {pages} page(s)")


# ---------- report ----------

def short(text, n=6):
    w = text.split()
    return " ".join(w[:n]) + (" ..." if len(w) > n else "")


def write_report(out, plan, changes, cover, pages, rules):
    d = docx.Document()
    s = d.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(1.8)
    s.top_margin = s.bottom_margin = Cm(1.6)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(10.5)
    st.paragraph_format.space_after = Pt(4)
    for n, z in (("Heading 1", 17), ("Heading 2", 12.5)):
        h = d.styles[n]
        h.font.name, h.font.size, h.font.color.rgb = "Calibri", Pt(z), RGBColor(0x1F, 0x3F, 0x77)
        h.element.rPr.rFonts.attrib.clear()
        h.element.rPr.rFonts.set(qn("w:ascii"), "Calibri")
        h.element.rPr.rFonts.set(qn("w:hAnsi"), "Calibri")
        h.paragraph_format.space_before, h.paragraph_format.space_after = Pt(10), Pt(3)
        h.paragraph_format.keep_with_next = True

    def table(head, rows, widths):
        t = d.add_table(rows=1, cols=len(head), style="Table Grid")
        t.autofit = False
        for r in [head, *rows]:
            cells = t.rows[0].cells if r is head else t.add_row().cells
            for c, x, w in zip(cells, r, widths):
                c.width = Cm(w)
                c.paragraphs[0].paragraph_format.space_after = Pt(1)
                run = c.paragraphs[0].add_run(str(x))
                run.font.size = Pt(9.5)
                run.bold = r is head
        for row in t.rows:
            pr = row._tr.get_or_add_trPr()
            pr.append(docx.oxml.OxmlElement("w:cantSplit"))
        t.rows[0]._tr.get_or_add_trPr().append(docx.oxml.OxmlElement("w:tblHeader"))
        d.add_paragraph().paragraph_format.space_after = Pt(2)

    d.add_heading(f"CV changes: {plan['role']}, {plan['company']}", 1)
    d.add_paragraph("For you only. Do not send this page with the CV.")
    ask = [c for c in changes if c["approval"]]
    d.add_heading("Before you send it", 2)
    todo = ["Read every changed line below. If you cannot explain one with proof, change it back."]
    if ask:
        todo.append(f"{len(ask)} line(s) have new wording. For campus placement where the old wording was approved by the placement cell or company mentor, "
                    "get the new wording approved, or run again in approved mode. For an off-campus application you can ignore this.")
    if plan["confirmed"]:
        todo.append("Keep proof ready for what you told us in chat: " + "; ".join(x["text"] for x in plan["confirmed"]))
    if pages is None:
        todo.append("Page length could not be checked here. Make sure it is one page.")
    elif pages > 1:
        todo.append(f"It runs to {pages} pages. Cut it to one.")
    for t in todo:
        d.add_paragraph(t, style="List Bullet")
    d.add_heading("What changed", 2)
    latest = {c["unit"]["id"]: c["new"] for c in changes if c["kind"] == "edit"}
    names = {"edit": "Reworded", "insert": "Added", "drop": "Removed", "order": "Reordered"}
    rows = []
    for c in changes:
        p = c["plan"]
        why = p.get("why", "")
        if p.get("use_case"):
            why += f"\nUse case: {p['use_case']}"
        for t, basis in (p.get("equivalent") or {}).items():
            why += f"\n'{t}' rests on: {basis}"
        old, new, kind = c["old"], c["new"], names[c["kind"]]
        if c["kind"] == "order":
            old, new, why = "", "New order:\n" + "\n".join(f"{i}. {short(re.sub(BULLET, '', latest.get(u['id'], u['text'])))}" for i, u in enumerate(c["items"], 1)), why or "Most relevant line first"
        if c["kind"] == "edit" and old == new:
            kind, new = "Bold only", "Bold: " + (", ".join(c["bold"]) or "none")
        if c["kind"] == "drop":
            why = why or "Least relevant to this role"
        rows.append([f"{kind}\n{(c['unit']['section'] or 'highlights').capitalize()}", old, new, why])
    table(["", "Before", "After", "Why"], rows, [2.6, 5.2, 5.4, 4.2])
    if cover:
        d.add_heading("What the job asks for", 2)
        say = {"direct": "Yes", "transferable": "Related experience", "gap": "No: gap"}
        table(["Requirement", "Type", "Do you have it?", "In the CV's words"],
              [[r["need"], "Must" if r["kind"] == "must" else "Nice to have", say[r["match"]] + (f". {r['note']}" if r.get("note") else ""),
                ("Yes" if r["after"] else "No") + (" (new)" if r["after"] and not r["before"] else "")] for r in cover], [5.6, 2.4, 6.4, 3.0])
    if plan["gaps"]:
        d.add_heading("Gaps, and what to say honestly", 2)
        for g in plan["gaps"]:
            p = d.add_paragraph(style="List Bullet")
            p.add_run(g["need"] + ": ").bold = True
            p.add_run(g["say"])
    if plan["defend"]:
        d.add_heading("Be ready to defend", 2)
        for q in plan["defend"]:
            p = d.add_paragraph(style="List Bullet")
            p.add_run(q["question"]).bold = True
            p.add_run(f"\nAbout: {q['line']}" + (f"\n{q['answer']}" if q.get("answer") else ""))
    path = out.with_name(out.stem + "-changes.docx")
    save(d, path)
    print(f"OK: {out}, {path.name}" + (f", preview {out.stem}.png and .pdf" if pages else ""))


# ---------- building from scratch ----------

def build(a):
    rep = Report()
    plan = load_plan(a.plan, rep)
    cv = plan.get("cv")
    lines = []
    files = plan.get("source_files", [])
    if not isinstance(files, list) or not files:
        sys.exit("PROBLEM: 'source_files' must list the student's own CV or notes, to check facts against")
    for f in files:
        lines += read_any(f)[1]
    ev = " ; ".join(lines + [x["text"] for x in plan["pool"]] + [x["text"] for x in plan["confirmed"]])
    if not isinstance(cv, dict) or not isinstance(cv.get("name"), str) or not isinstance(cv.get("sections"), list):
        sys.exit("PROBLEM: 'cv' needs name, contact and sections")
    terms = [t for r in plan["requirements"] for t in r.get("terms", [])]
    text = []
    rules = {"no_full_stop": True, "max_chars": 230}

    def fact(where, t, bullet=False, strict=False):
        if not isinstance(t, str):
            rep.problem(f"{where}: must be text")
            return
        text.append(t)
        fact_gate(rep, where, squeeze(t), ev, terms, strict=strict)
        if bullet:
            style_checks(rep, where, squeeze(t), rules)

    fact("name", cv["name"], strict=True)
    fact("contact", cv.get("contact", ""), strict=True)
    for s in cv["sections"]:
        if not isinstance(s, dict) or not isinstance(s.get("title"), str) or not isinstance(s.get("items"), list) or not s["items"]:
            rep.problem("each section needs a title and a list of items")
            continue
        for i, it in enumerate(s["items"], 1):
            w = f"{s['title']} {i}"
            if not isinstance(it, dict) or set(it) - {"left", "right", "bullets", "text"}:
                rep.problem(f"{w}: an item has left, right, bullets or text")
                continue
            for k in ("left", "right", "text"):
                if k in it:
                    fact(f"{w} {k}", it[k], strict=k != "text")
            for j, b in enumerate(it.get("bullets", []), 1):
                fact(f"{w} bullet {j}", b, True)
    rep.show()
    cover = coverage(plan, " \n ".join(lines), " \n ".join(text))
    if a.check:
        print("OK: the plan passes.")
        print_cover(cover)
        return
    out = Path(a.out).with_suffix(".docx")
    for size in (10.5, 10, 9.5):
        save(lay_out(cv, size), out)
        pages = preview([out], out.with_suffix(""))[0]
        if pages in (None, 1):
            break
    page_message(pages, None, True)
    changes = [{"kind": "insert", "unit": {"section": "whole CV"}, "old": "", "new": "Rebuilt from your notes in a clean one-page layout", "bold": [], "plan": {"why": "No Word file to edit"}, "approval": True}]
    write_report(out, plan, changes, cover, pages, {})
    print_cover(cover)


def lay_out(cv, size):
    d = docx.Document()
    s = d.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(1.6)
    s.top_margin = s.bottom_margin = Cm(1.3)
    width = s.page_width - s.left_margin - s.right_margin
    n = d.styles["Normal"]
    n.font.name, n.font.size = "Calibri", Pt(size)
    n.paragraph_format.space_after, n.paragraph_format.line_spacing = Pt(1), 1.0
    p = d.add_paragraph()
    r = p.add_run(cv["name"])
    r.bold, r.font.size = True, Pt(size + 7)
    d.add_paragraph(cv.get("contact", ""))
    for sec in cv["sections"]:
        h = d.add_paragraph(style="Heading 2")
        h.paragraph_format.space_before, h.paragraph_format.space_after = Pt(7), Pt(2)
        r = h.add_run(sec["title"].upper())
        r.font.name, r.font.size, r.font.color.rgb = "Calibri", Pt(size), RGBColor(0x1F, 0x3F, 0x77)
        border = docx.oxml.parse_xml('<w:pBdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:bottom w:val="single" w:sz="6" w:space="1" w:color="1F3F77"/></w:pBdr>')
        ppr = h._p.get_or_add_pPr()
        spacing = ppr.find(qn("w:spacing"))
        spacing.addprevious(border) if spacing is not None else ppr.append(border)
        for it in sec["items"]:
            if it.get("left") or it.get("right"):
                p = d.add_paragraph()
                p.paragraph_format.keep_with_next = bool(it.get("bullets"))
                p.paragraph_format.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
                p.add_run(it.get("left", "")).bold = True
                if it.get("right"):
                    p.add_run("\t" + it["right"])
            if it.get("text"):
                d.add_paragraph(it["text"])
            for b in it.get("bullets", []):
                q = d.add_paragraph(b, style="List Bullet")
                q.paragraph_format.space_after = Pt(1)
    return d


def read(a):
    dump = []
    for n, f in enumerate(a.files):
        cv, lines = read_any(f)
        print(f"# {Path(f).name}")
        if cv:
            for t in cv.side:
                print("header/footer (not editable):", t)
            last = None
            for u in cv.units:
                if u["section"] != last:
                    last = u["section"]
                    print(f"\n[{last or 'top'}]")
                extra = f"  bold: {u['bold']}" if u["bold"] and u["kind"] == "bullet" else ""
                print(f"{u['id']} {u['kind']} {len(u['text'])}c: {u['text']}{extra}")
                dump.append({k: v for k, v in u.items() if k not in ("p", "raw")} | {"file": Path(f).name})
            if n:
                print("CHECK: ids start again in each file. Only the first file's ids can be edited; copy lines from the others into 'pool'.")
        else:
            for i, t in enumerate(lines, 1):
                print(f"L{i}: {t}")
                dump.append({"id": f"L{i}", "text": t, "file": Path(f).name})
    if a.json:
        Path(a.json).write_text(json.dumps(dump, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("read")
    r.add_argument("files", nargs="+")
    r.add_argument("--json")
    p = sub.add_parser("apply")
    p.add_argument("cv")
    p.add_argument("plan")
    p.add_argument("--rules")
    b = sub.add_parser("build")
    b.add_argument("plan")
    for x in (p, b):
        x.add_argument("--out")
        x.add_argument("--check", action="store_true", help="check only, write nothing")
    a = ap.parse_args()
    if a.cmd != "read" and not a.check and not a.out:
        sys.exit("PROBLEM: --out is needed")
    {"read": read, "apply": apply, "build": build}[a.cmd](a)


if __name__ == "__main__":
    main()
