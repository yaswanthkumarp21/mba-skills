"""Check a brief.json and print it as a one-page A4 PDF.

    python render.py brief.json --out Company-role-brief.pdf [--check]

Writes the PDF, a PNG preview and a -sources.md file. PROBLEM lines stop the PDF (exit 1).
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

LENSES = {"consulting": "#1f5f5b", "finance": "#1f3f77", "marketing": "#9a3412", "strategy": "#55337a", "hr": "#7a2e5d"}
LENS_TITLE = {
    "consulting": "Through a consulting lens",
    "finance": "Through a finance lens",
    "marketing": "Through a marketing lens",
    "strategy": "Through a strategy lens",
    "hr": "Through a people lens",
}
# field: (required, allowed keys of an item, required keys of an item, min items, max items)
LISTS = {
    "numbers": (True, {"label", "value", "period", "note", "src"}, {"label", "value", "period", "src"}, 4, 6),
    "news": (True, {"date", "what", "so_what", "src"}, {"date", "what", "so_what", "src"}, 3, 4),
    "rivals": (True, {"name", "vs", "src"}, {"name", "vs", "src"}, 2, 3),
    "lens_points": (True, {"head", "text", "src"}, {"head", "text"}, 4, 5),
    "questions": (True, {"q", "angle"}, {"q", "angle"}, 3, 4),
    "calc": (False, {"result", "how"}, {"result", "how"}, 0, 99),
    "sources": (True, {"id", "publisher", "title", "url", "date", "opened", "evidence"},
                {"id", "publisher", "url", "date", "opened"}, 1, 40),
}
TEXTS = {"company": True, "entity": True, "lens": True, "role": True, "date": True, "one_line": True, "your_angle": False}
OTHER = {"money", "come_in", "ask", "careful", "cv_facts"}
WORDS = {"entity": 20, "role": 12, "one_line": 30, "your_angle": 45, "money.text": 45, "numbers.note": 10,
         "news.what": 24, "news.so_what": 24, "rivals.vs": 20, "lens_points.text": 35, "come_in.problem": 45,
         "come_in.view": 45, "questions.angle": 28, "questions.q": 25, "ask": 25, "careful": 25}
SIZES = [9.6, 9.3, 9.0, 8.7, 8.4, 8.1, 7.8]  # body point sizes tried, largest first

NUM = re.compile(r"(?<![\w.])(?:[-\u2212+]\s?)?[₹$€£]?\s?(\d[\d,]*(?:\.\d+)?)(?![\d])")
PERIOD = re.compile(
    r"\b(?:FY\s?'?\d{2,4}(?:\s?[-\u2013/]\s?\d{2,4})?|[QH][1-4]\b|CY\s?\d{2,4}|(?:19|20)\d{2}(?:\s?[-\u2013/]\s?\d{2})?(?!\d|[,.]\d|\s?%))",
    re.I)
MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
DAY = re.compile(rf"\b(?:\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH}|{MONTH}\s+\d{{1,2}}(?!\d|[,.]\d|\s?%))\b")
UNITS = (("%", r"%|per cent|percent"), ("cr", r"cr\b|crore"), ("lakh", r"lakh|lac\b"), ("million", r"mn\b|million"), ("billion", r"bn\b|billion"),
         ("trillion", r"tn\b|trillion"), ("bps", r"bps|basis"), ("times", r"x\b|times"))
CURRENCIES = (("rupees", r"(₹|\bRs\.?|\bINR)\s?$"), ("dollars", r"(\$|\bUSD)\s?$"), ("euros", r"(€|\bEUR)\s?$"), ("pounds", r"(£|\bGBP)\s?$"))


def measures(text):
    """{figure: (units seen, currencies seen)} so that 4,212 cr is not read as 4,212 lakh or dollars."""
    out, text = {}, str(text)
    for m in NUM.finditer(text):
        raw = m.group(1).replace(",", "")
        value = (raw.rstrip("0").rstrip(".") if "." in raw else raw).lstrip("0") or "0"
        after = text[m.end():m.end() + 14].lower().lstrip(" -\u2013")
        units, curs = out.setdefault(value, (set(), set()))
        units.update(next(([name] for name, pat in UNITS if re.match(pat, after)), []))
        curs.update(next(([name] for name, pat in CURRENCIES if re.search(pat, text[max(0, m.start(1) - 5):m.start(1)], re.I)), []))
    return out


def is_str(v):
    return isinstance(v, str) and v.strip() != ""


def day_of(text):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ValueError(text)
    return dt.date.fromisoformat(text)


def figures(text):
    """Figures in a text as normalised strings, leaving out years, periods and small plain counts."""
    text = PERIOD.sub(" ", DAY.sub(" ", str(text)))
    found = []
    for m in NUM.finditer(text):
        raw = m.group(1).replace(",", "")
        value = raw.rstrip("0").rstrip(".") if "." in raw else raw
        value = value.lstrip("0") or "0"
        after = text[m.end():m.end() + 14].lower().lstrip(" -\u2013")
        before = text[max(0, m.start() - 1):m.start(1)]
        unit = re.match(r"(%|per cent|percent|pp\b|bps|basis|cr\b|crore|lakh|mn|million|bn|billion|trillion|x\b|times)", after)
        if "." not in value and int(value) <= 12 and not unit and not re.search(r"[₹$€£]", before):
            continue
        found.append((value, m.group(0).strip()))
    return found


class Checker:
    def __init__(self, brief):
        self.b, self.problems, self.checks = brief, [], []

    def problem(self, msg):
        self.problems.append(msg)

    def words(self, key, where, text):
        n = len(str(text).split())
        if n > WORDS[key]:
            self.problem(f"{where}: {n} words, limit {WORDS[key]}")

    def run(self):
        b = self.b
        if not isinstance(b, dict):
            self.problem("brief.json must be one JSON object")
            return
        for key in sorted(set(b) - set(TEXTS) - set(LISTS) - OTHER):
            self.problem(f"unknown field '{key}'")
        for key, need in TEXTS.items():
            if key in b and not isinstance(b[key], str) or need and not is_str(b.get(key)):
                self.problem(f"'{key}' must be text")
        for key, (need, allowed, required, low, high) in LISTS.items():
            items = b.get(key, [])
            if key in b and not isinstance(items, list) or need and key not in b:
                self.problem(f"'{key}' must be a list")
                b[key] = []
                continue
            if not low <= len(items) <= high:
                self.problem(f"'{key}': {len(items)} items, needs {low} to {high}")
            good = []
            for i, item in enumerate(items, 1):
                if not isinstance(item, dict):
                    self.problem(f"{key} {i}: must be an object")
                    continue
                for extra in sorted(set(item) - allowed):
                    self.problem(f"{key} {i}: unknown field '{extra}'")
                missing = [k for k in sorted(required) if item.get(k) in (None, "", [])]
                if missing:
                    self.problem(f"{key} {i}: missing {', '.join(missing)}")
                good.append(item)
            b[key] = good
        for key, fields in (("money", {"text", "split", "split_label", "src"}), ("come_in", {"problem", "view", "src"})):
            v = b.get(key)
            if not isinstance(v, dict):
                self.problem(f"'{key}' must be an object")
                b[key] = {}
                continue
            for extra in sorted(set(v) - fields):
                self.problem(f"{key}: unknown field '{extra}'")
            for need in ({"text"} if key == "money" else {"problem", "view"}):
                if not is_str(v.get(need)):
                    self.problem(f"{key}: missing {need}")
        for key, low, high in (("ask", 2, 3), ("careful", 1, 4), ("cv_facts", 0, 99)):
            v = b.get(key, [])
            if not isinstance(v, list) or not all(isinstance(x, (str, int, float)) for x in v):
                self.problem(f"'{key}' must be a list of texts")
                b[key] = []
            elif not low <= len(v) <= high:
                self.problem(f"'{key}': {len(v)} items, needs {low} to {high}")
        for key in ("numbers", "news", "rivals", "lens_points", "money", "come_in"):
            for i, item in enumerate(b[key] if isinstance(b[key], list) else [b[key]], 1):
                src = item.get("src") or []
                if not isinstance(src, list) or not all(isinstance(x, (int, str)) for x in src):
                    self.problem(f"{key} {i}: src must be a list of source ids, like [1, 3]")
                for f, v in item.items():
                    if f not in ("src", "split") and not isinstance(v, (str, int, float)):
                        self.problem(f"{key} {i}: {f} must be text")
        for i, s in enumerate(b["sources"], 1):
            if not isinstance(s.get("id"), (int, str)):
                self.problem(f"sources {i}: id must be a number")
        for n in b["news"]:
            n["date"] = str(n.get("date"))
        if self.problems:
            return
        self.values()

    def values(self):
        b = self.b
        if b["lens"] not in LENSES:
            self.problem(f"lens '{b['lens']}' is not one of {', '.join(LENSES)}")
        try:
            today = day_of(b["date"])
        except ValueError:
            self.problem("date must be YYYY-MM-DD")
            return
        if today > dt.date.today():
            self.problem("date is in the future")
        self.sources = {}
        for s in b["sources"]:
            if s["id"] in self.sources:
                self.problem(f"source id {s['id']} used twice")
            if urlparse(str(s["url"])).scheme not in ("http", "https"):
                self.problem(f"source {s['id']}: url must start with http")
            if not isinstance(s.get("evidence", []), list):
                self.problem(f"source {s['id']}: evidence must be a list")
                s["evidence"] = []
            if not re.fullmatch(r"\d{4}(-\d{2}){0,2}|undated", str(s["date"])):
                self.problem(f"source {s['id']}: date must be YYYY, YYYY-MM, YYYY-MM-DD or undated")
            self.sources[s["id"]] = s

        for i, n in enumerate(b["news"], 1):
            try:
                day = day_of(n["date"])
            except ValueError:
                self.problem(f"news {i}: date must be YYYY-MM-DD")
                continue
            if day > today:
                self.problem(f"news {i}: dated after the brief")
            elif (today - day).days > 366:
                self.checks.append(f"news {i} is over a year old ({n['date']})")
        dates = [n["date"] for n in b["news"]]
        if dates != sorted(dates, reverse=True):
            self.problem("news must be newest first")
        elif dates and (today - dt.date.fromisoformat(dates[0])).days > 90:
            self.checks.append("no news from the last 90 days: search again, or say so in 'careful'")

        split = b["money"].get("split")
        if split:
            try:
                total = sum(float(x["pct"]) for x in split)
                [x["label"] for x in split]
            except (KeyError, TypeError, ValueError):
                self.problem("money.split items need label and a numeric pct")
            else:
                if not 2 <= len(split) <= 5:
                    self.problem("money.split needs 2 to 5 slices")
                if abs(total - 100) > 1:
                    self.problem(f"money.split adds to {total:g}, not 100")
                if not b["money"].get("split_label"):
                    self.problem("money.split needs split_label (what is split, and the period)")

        self.cited("money", b["money"], ["text", "split_label"], extra=" ".join(f"{float(x['pct']):g}%" for x in split or [] if isinstance(x, dict) and str(x.get('label')).lower() != "other" and isinstance(x.get("pct"), (int, float))))
        for key, fields in (("numbers", ["label", "value", "note"]), ("news", ["what", "so_what"]),
                            ("rivals", ["name", "vs"]), ("lens_points", ["head", "text"])):
            for i, item in enumerate(b[key], 1):
                need = key in ("numbers", "news", "rivals") or key == "lens_points" and not str(item["text"]).startswith("Our read:")
                self.cited(f"{key} {i}", item, fields, need=need)
        self.cited("come_in", b["come_in"], ["problem", "view"])
        for i, q in enumerate(b["questions"], 1):
            self.cited(f"questions {i}", q, ["q", "angle"], whole=True)
        for key in ("one_line", "entity", "role", "your_angle"):
            self.cited(key, {key: b.get(key, "")}, [key], whole=True)
        for i, a in enumerate(b["ask"], 1):
            self.cited(f"ask {i}", {"a": a}, ["a"], whole=True)

        for key in ("entity", "role", "one_line", "your_angle"):
            self.words(key, key, b.get(key, ""))
        self.words("money.text", "money.text", b["money"]["text"])
        for f in ("problem", "view"):
            self.words(f"come_in.{f}", f"come_in.{f}", b["come_in"][f])
        for path in WORDS:
            key, _, f = path.partition(".")
            if key in LISTS:
                for i, item in enumerate(b[key], 1):
                    self.words(path, f"{key} {i} {f}", item.get(f, ""))
        for key in ("ask", "careful"):
            for i, t in enumerate(b[key], 1):
                self.words(key, f"{key} {i}", t)
        known = {v for s in self.b["sources"] for x in s.get("evidence", []) for v, _ in all_figures(x)}
        known |= {v for c in b.get("calc", []) for v, _ in all_figures(c["result"])}
        for i, t in enumerate(b["careful"], 1):
            for value, shown in figures(t):
                if value not in known:
                    self.checks.append(f"careful {i}: '{shown}' is in no source; keep it only as a warning")
        used = {s for v in self.all_src() for s in v}
        for sid in self.sources:
            if sid not in used:
                self.checks.append(f"source {sid} is not cited anywhere")

    def all_src(self):
        b = self.b
        for item in [b["money"], b["come_in"], *b["numbers"], *b["news"], *b["rivals"], *b["lens_points"]]:
            yield item.get("src") or []

    def cited(self, where, item, fields, need=False, whole=False, extra=""):
        """Figures must be in the evidence of the cited sources (or of any source when whole is True)."""
        src = item.get("src") or []
        if not isinstance(src, list):
            self.problem(f"{where}: src must be a list of ids")
            return
        for s in [s for s in src if s not in self.sources]:
            self.problem(f"{where}: source {s} does not exist")
        src = [self.sources[s] for s in src if s in self.sources]
        opened = [s for s in src if s["opened"] is True]
        if need and not opened:
            self.problem(f"{where}: needs a source you opened")
        pool = [s for s in self.sources.values() if s["opened"] is True] if whole else opened
        known = {v for s in pool for e in s.get("evidence", []) for v, _ in all_figures(e)}
        known |= {v for c in self.b.get("calc", []) for v, _ in all_figures(c["result"])}
        known |= {v for c in self.b.get("cv_facts", []) for v, _ in all_figures(c)}
        text = " ; ".join(str(item.get(f, "")) for f in fields) + " ; " + extra
        for value, shown in figures(text):
            if value not in known:
                self.problem(f"{where}: figure '{shown}' is not in the evidence of its sources")
        seen = [e for s in pool for e in s.get("evidence", [])] + [c["result"] for c in self.b.get("calc", [])] + list(self.b.get("cv_facts", []))
        backed = measures(" ; ".join(map(str, seen)))
        for f in [*(str(item.get(f, "")) for f in fields), extra]:
            for value, (units, curs) in measures(DAY.sub(" ", PERIOD.sub(" ", f))).items():
                for mine, theirs in zip((units, curs), backed.get(value, (set(), set()))):
                    if mine and theirs and not mine & theirs:
                        self.problem(f"{where}: {value} is in {'/'.join(sorted(mine))} on the page but {'/'.join(sorted(theirs))} in the evidence")
        if src and not whole:
            self.wording(where, " . ".join(str(item.get(f, "")) for f in fields if f not in ("so_what", "label")), src)

    def wording(self, where, text, sources):
        """Words carry claims too: point out names, and whole lines, that the cited evidence never mentions."""
        said = " ".join(str(x) for s in sources for x in [s.get("publisher", ""), s.get("title", ""), *s.get("evidence", [])])
        said += " " + str(self.b.get("company", ""))
        low = {w[:5] for w in re.findall(r"[a-z]{3,}", said.lower())}
        low |= {w.rstrip("s")[:5] for w in re.findall(r"[a-z]{3,}", said.lower())}
        names = [m.group(0) for part in re.split(r"(?<=[.:;?!])\s+", text) for m in re.finditer(r"(?<!^)\b[A-Z][A-Za-z&]{2,}", part)]
        new = [n for n in dict.fromkeys(names) if n.lower()[:5] not in low and n.lower().rstrip("s")[:5] not in low and not re.fullmatch(MONTH, n)]
        if new:
            self.checks.append(f"{where}: {', '.join(new)} not mentioned in the cited evidence; confirm on the source or remove")
        content = [w[:5] for w in re.findall(r"[a-z]{5,}", text.lower())]
        if where.startswith(("news", "rivals")) and len(content) >= 5 and sum(w in low for w in content) / len(content) < 0.2:
            self.checks.append(f"{where}: the cited evidence shares almost no words with this line; check the source really says it")


def all_figures(text):
    """Every number in a piece of evidence, small counts included."""
    out = []
    for m in NUM.finditer(str(text)):
        raw = m.group(1).replace(",", "")
        value = raw.rstrip("0").rstrip(".") if "." in raw else raw
        out.append((value.lstrip("0") or "0", raw))
    return out


# ---------- page ----------

def e(text):
    return html.escape(str(text))


def refs(item):
    src = item.get("src") or []
    return f"<sup>{','.join(e(s) for s in src)}</sup>" if src else ""


def nice_date(text):
    try:
        if re.fullmatch(r"\d{4}-\d{2}", text):
            return f"{dt.date.fromisoformat(text + '-01'):%b %Y}"
        d = dt.date.fromisoformat(text)
        return f"{d.day} {d:%b %Y}"
    except ValueError:
        return text


def page_html(b, size, zoom_gap=1.0):
    accent = LENSES[b["lens"]]
    m = b["money"]
    bar = ""
    if m.get("split"):
        shades = [100, 74, 52, 34, 20]
        parts, keys = [], []
        for i, x in enumerate(m["split"]):
            tone = f"color-mix(in srgb, {accent} {shades[i]}%, white)"
            parts.append(f'<i style="width:{float(x["pct"])}%;background:{tone}"></i>')
            keys.append(f'<span><i style="background:{tone}"></i>{e(x["label"])} <b>{float(x["pct"]):g}%</b></span>')
        bar = f'<div class="bar">{"".join(parts)}</div><div class="key">{"".join(keys)}</div><div class="cap">{e(m["split_label"])}</div>'
    numbers = "".join(
        f'<div class="n"><b>{e(n["value"])}</b><span>{e(n["label"])}{refs(n)}</span><em>{e(n["period"])}{" · " + e(n["note"]) if n.get("note") else ""}</em></div>'
        for n in b["numbers"])
    news = "".join(
        f'<div class="nw"><time>{nice_date(n["date"])}</time><p>{e(n["what"])}{refs(n)}<br><span class="so">{e(n["so_what"])}</span></p></div>'
        for n in b["news"])
    lens = "".join(f'<li><b>{e(p["head"])}.</b> {e(p["text"])}{refs(p)}</li>' for p in b["lens_points"])
    rivals = "".join(f'<li><b>{e(r["name"])}:</b> {e(r["vs"])}{refs(r)}</li>' for r in b["rivals"])
    qs = "".join(f'<li><b>{e(q["q"])}</b><br>{e(q["angle"])}</li>' for q in b["questions"])
    ask = "".join(f"<li>{e(a)}</li>" for a in b["ask"])
    care = "".join(f"<li>{e(c)}</li>" for c in b["careful"])
    c = b["come_in"]
    angle = f"<p>{e(b['your_angle'])}</p>" if is_str(b.get("your_angle")) else \
        '<p class="fill">Write it here: one thing you did that fits the problem above, with its result.</p><div class="line"></div><div class="line"></div>'
    cited = {s for v in Checker(b).all_src() for s in v}
    src = " &nbsp; ".join(
        f'<a href="{e(s["url"])}"><b>{e(s["id"])}</b> {e(s["publisher"])}, {e(nice_date(str(s["date"])))}</a>'
        for s in b["sources"] if s["id"] in cited)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>{e(b['company'])}: {e(b['role'])}</title><style>
@page{{size:A4;margin:0}}*{{box-sizing:border-box;margin:0;padding:0}}
html{{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
body{{width:210mm;padding:9mm 11mm 7mm;font:{size}pt/1.34 "Segoe UI","Helvetica Neue",Arial,"Noto Sans",sans-serif;color:#1c1f24}}
h1{{font-size:2.35em;line-height:1.05;letter-spacing:-.015em}}
h2{{font-size:1.06em;color:{accent};margin-bottom:.3em}}
header{{display:flex;justify-content:space-between;align-items:flex-end;gap:8mm;border-bottom:1.6pt solid {accent};padding-bottom:.6em}}
header div:last-child{{text-align:right;flex:none;max-width:75mm}}header small{{color:#555b66;font-size:.92em}}
.one{{font-size:1.22em;line-height:1.32;font-weight:600;margin:.65em 0 .7em}}
.nums{{display:grid;grid-template-columns:repeat({3 if len(b['numbers']) in (5, 6) else 4},1fr);gap:.55em 5mm;padding:.6em 0;border-top:.5pt solid #cfd3da;border-bottom:.5pt solid #cfd3da}}
.n b{{display:block;font-size:1.5em;line-height:1.15;color:{accent}}}.n span{{font-weight:600}}.n em{{display:block;font-style:normal;color:#555b66;font-size:.92em}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:0 7mm;margin-top:.75em}}
section{{margin-bottom:{.8 * zoom_gap}em;break-inside:avoid}}
ul,ol{{padding-left:1.25em}}li{{margin-bottom:.28em}}li::marker{{color:{accent};font-weight:700}}
.bar{{display:flex;height:.75em;margin:.45em 0 .35em}}.bar i{{display:block;border-right:1pt solid #fff}}
.key{{display:flex;flex-wrap:wrap;gap:0 1em}}.key i{{display:inline-block;width:.65em;height:.65em;margin-right:.35em}}.cap{{color:#555b66;font-size:.9em}}
.nw{{display:grid;grid-template-columns:5.9em 1fr;gap:.5em;margin-bottom:.4em}}time{{white-space:nowrap;font-weight:600;color:#555b66;font-size:.92em;padding-top:.08em}}
.so{{color:{accent};font-weight:600}}
.box{{background:color-mix(in srgb,{accent} 8%,white);padding:.65em .8em}}.box p+p{{margin-top:.35em}}
sup{{font-size:.68em;color:#6a707b;line-height:0;margin-left:.1em;font-weight:400}}
.fill{{color:#555b66}}.line{{border-bottom:.6pt solid #9aa0ab;height:1.7em}}
footer{{border-top:.5pt solid #cfd3da;padding-top:.45em;font-size:.8em;line-height:1.35;color:#555b66}}footer a{{color:inherit;text-decoration:none}}
</style><body><header><div><h1>{e(b['company'])}</h1><small>{e(b['entity'])}</small></div><div><b>{e(b['role'])}</b><br><small>Researched {nice_date(b['date'])}</small></div></header>
<p class="one">{e(b['one_line'])}</p><div class="nums">{numbers}</div>
<div class="cols"><div>
<section><h2>How it makes money</h2><p>{e(m['text'])}{refs(m)}</p>{bar}</section>
<section><h2>What changed lately, and your point</h2>{news}</section>
<section><h2>Rivals</h2><ul>{rivals}</ul></section>
<section><h2>You can ask</h2><ul>{ask}</ul></section>
<section><h2>Careful</h2><ul>{care}</ul></section>
</div><div>
<section><h2>{LENS_TITLE[b['lens']]}</h2><ul>{lens}</ul></section>
<section class="box"><h2>Where you come in</h2><p>{e(c['problem'])}{refs(c)}</p><p><b>A first view:</b> {e(c['view'])}</p></section>
<section><h2>They may ask</h2><ol>{qs}</ol></section>
<section><h2>Your angle</h2>{angle}</section>
</div></div><footer>{src}</footer></body></html>"""


def find_browser():
    env = os.environ.get("BRIEF_BROWSER")
    names = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge", "microsoft-edge"]
    paths = [env] if env else []
    for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
        if root:
            paths += [f"{root}/Google/Chrome/Application/chrome.exe", f"{root}/Microsoft/Edge/Application/msedge.exe"]
    paths += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    for p in paths:
        if p and Path(p).is_file():
            return p
    return next((shutil.which(n) for n in names if shutil.which(n)), None)


def print_pdf(browser, text, folder, name):
    page, pdf = folder / f"{name}.html", folder / f"{name}.pdf"
    page.write_text(text, encoding="utf-8")
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
                    f"--user-data-dir={folder / 'profile'}", f"--print-to-pdf={pdf}", page.as_uri()],
                   check=False, capture_output=True, timeout=90)
    if not pdf.is_file():
        sys.exit("PROBLEM: the browser did not produce a PDF. Set BRIEF_BROWSER to the path of Chrome or Edge.")
    return pdf


def sources_md(b):
    out = [f"# {b['company']}: sources", "", f"Researched {b['date']}. Numbers in brackets match the small numbers on the page.", ""]
    for s in b["sources"]:
        out.append(f"## [{s['id']}] {s['publisher']}: {s.get('title', '')}".rstrip(": "))
        out.append(f"{s['url']}  \nDated {s['date']}. {'Opened and read.' if s['opened'] is True else 'NOT opened; not used for figures.'}")
        out += [f"- {x}" for x in s.get("evidence", [])] + [""]
    if b.get("calc"):
        out += ["## Worked out, not quoted", *[f"- {c['result']}: {c['how']}" for c in b["calc"]], ""]
    out += ["## Careful", *[f"- {c}" for c in b["careful"]], ""]
    return "\n".join(out)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("brief")
    ap.add_argument("--out", required=False)
    ap.add_argument("--check", action="store_true", help="check only, no PDF")
    a = ap.parse_args()
    try:
        b = json.loads(Path(a.brief).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as err:
        sys.exit(f"PROBLEM: cannot read {a.brief}: {err}")
    c = Checker(b)
    c.run()
    for t in c.checks:
        print("CHECK:", t)
    for t in c.problems:
        print("PROBLEM:", t)
    if c.problems:
        print(f"{len(c.problems)} problem(s). No PDF written.")
        sys.exit(1)
    if a.check:
        print("OK: no problems.")
        return
    if not a.out:
        sys.exit("PROBLEM: --out is needed")
    try:
        import pymupdf
    except ImportError:
        sys.exit("PROBLEM: PyMuPDF is missing. Run: python -m pip install pymupdf")
    browser = find_browser()
    if not browser:
        sys.exit("PROBLEM: no Chrome, Edge or Chromium found. Set BRIEF_BROWSER to its path.")
    out = Path(a.out).with_suffix(".pdf")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        low, high, best = 0, len(SIZES) - 1, None
        while low <= high:  # find the largest type that still gives one page
            mid = (low + high) // 2
            pdf = print_pdf(browser, page_html(b, SIZES[mid]), tmp, f"s{mid}")
            with pymupdf.open(pdf) as doc:
                fits = len(doc) == 1
            if fits:
                best, high = (mid, pdf), mid - 1
            else:
                low = mid + 1
                with pymupdf.open(pdf) as doc:
                    spill = sum(len(p.get_text().strip().splitlines()) for p in list(doc)[1:])
        if not best:
            print(f"About {spill} printed lines spill onto the next page. Drop a news item or a question first.")
            print(f"PROBLEM: does not fit one page even at {SIZES[-1]}pt. Cut the weakest lines. No PDF written.")
            sys.exit(1)
        try:
            shutil.copyfile(best[1], out)
        except PermissionError:
            sys.exit(f"PROBLEM: {out} is open in another program. Close it and run again.")
    with pymupdf.open(out) as doc:
        page = doc[0]
        bottom = max((blk[3] for blk in page.get_text("blocks")), default=0) / page.rect.height
        page.get_pixmap(dpi=130).save(out.with_suffix(".png"))
    side = out.with_name(out.stem + "-sources.md")
    side.write_text(sources_md(b), encoding="utf-8")
    if bottom < 0.85:
        print(f"CHECK: the page is only {bottom:.0%} full; add the next most useful point")
    if SIZES[best[0]] <= 8.1:
        print(f"CHECK: type had to shrink to {SIZES[best[0]]}pt; cutting a line or two would read better")
    print(f"OK: {out} (one page, {SIZES[best[0]]}pt), preview {out.with_suffix('.png').name}, {side.name}")


if __name__ == "__main__":
    main()
