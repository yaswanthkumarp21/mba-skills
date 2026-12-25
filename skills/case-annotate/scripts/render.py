#!/usr/bin/env python3
"""Draw highlights, margin notes, boxes and solution pages onto a case PDF.

Usage: python render.py --work WORKDIR --notes notes.json --out CASE_annotated.pdf [--dry-run]

notes.json format: see ../references/notes-format.md
The source PDF is never modified; every run rebuilds from it. Nothing is written while there is a PROBLEM.
Exit code 2 = something needs fixing (unmatched phrase, note overflow, bad id).
"""
import argparse, json, math, re, sys, unicodedata
from pathlib import Path

try:
    import pymupdf
except ImportError:
    sys.exit("PyMuPDF missing: python -m pip install pymupdf")

HERE = Path(__file__).resolve().parent
MARGIN_W = 300
COLUMN_GAP = 18  # points of empty space that mean "another column starts here"
FILL = {"yellow": (1, .92, .25), "pink": (1, .62, .75), "blue": (.55, .82, 1)}
INK = {"blue": (.09, .17, .55), "red": (.80, .08, .08), "black": (.1, .1, .1)}
LEADER = {"yellow": (.85, .66, 0), "pink": (.85, .25, .45), "blue": (.15, .50, .90)}
DEFAULT_LEGEND = {"yellow": "facts, numbers, decision points", "pink": "problems, red flags, root causes",
                  "blue": "why it happens"}
RED, BLUE = INK["red"], INK["blue"]
PURPLE = (.45, .10, .62)
SHAPES = {"player": "key person or organisation (first mention)", "question": "the question to answer",
          "number": "causes / options, as labelled in the solution",
          "circle": "quote this exactly", "underline": "evidence for the answer",
          "bar": "reread before class", "star": "the case turns on this", "cross": "ruled out"}


# ---------------------------------------------------------------- fonts and text
def load_fonts():
    """Handwriting font first, then fallbacks for glyphs it lacks (rupee, arrows)."""
    dirs = [HERE.parent / "assets" / "fonts", Path("C:/Windows/Fonts"),
            Path.home() / "AppData/Local/Microsoft/Windows/Fonts", Path("/Library/Fonts"),
            Path("/usr/share/fonts")]

    def find(names):
        for name in names:
            for d in dirs:
                if not d.is_dir():
                    continue
                hit = next(d.rglob(name), None)
                if hit:
                    return hit
        return None

    hand = find(["Caveat*.ttf", "Kalam-Regular.ttf", "Inkfree.ttf", "segoepr.ttf", "comic.ttf"])
    chain = [pymupdf.Font(fontfile=str(hand))] if hand else []
    for name in ("seguisym.ttf", "arial.ttf", "DejaVuSans.ttf"):
        f = find([name])
        if f:
            chain.append(pymupdf.Font(fontfile=str(f)))
    chain.append(pymupdf.Font("helv"))
    return chain, (hand.name if hand else "none")


class Ink:
    def __init__(self):
        self.fonts, self.hand = load_fonts()
        self.missing = set()
        self.problems = []
        self.k = 1.18 if self.hand.startswith("Caveat") else 1.0  # Caveat prints small

    def lh(self, size):
        return size * 1.12 * self.k

    def runs(self, s):
        out = []
        for ch in s:
            font = next((f for f in self.fonts if ch == " " or f.has_glyph(ord(ch))), None)
            if font is None:
                self.missing.add(ch)
                font = self.fonts[0]
            if out and out[-1][0] is font:
                out[-1][1] += ch
            else:
                out.append([font, ch])
        return out

    def width(self, s, size):
        return sum(f.text_length(t, size * self.k) for f, t in self.runs(s))

    def wrap(self, text, size, width):
        lines = []
        for para in str(text).split("\n"):
            line = ""
            for word in para.split(" "):
                trial = f"{line} {word}".strip()
                if line and self.width(trial, size) > width:
                    lines.append(line)
                    line = word
                else:
                    line = trial
                while self.width(line, size) > width and len(line) > 1:  # unbroken long token
                    cut = len(line) - 1
                    while cut > 1 and self.width(line[:cut], size) > width:
                        cut -= 1
                    lines.append(line[:cut])
                    line = line[cut:]
            lines.append(line)
        return lines

    def write(self, page, x, y, lines, size, colour):
        """y is the top of the first line. Returns the bottom."""
        if not lines:
            return y
        tw = pymupdf.TextWriter(page.rect)
        for line in lines:
            pos = x
            for font, t in self.runs(line):
                tw.append((pos, y + size * .85 * self.k), t, font=font, fontsize=size * self.k)
                pos += font.text_length(t, size * self.k)
            y += self.lh(size)
        tw.write_text(page, color=colour)
        return y


def ink_of(text, given=None):
    if given in INK:
        return INK[given]
    if text.startswith("FQ"):
        return INK["red"]
    return INK["blue"]


# ---------------------------------------------------------------- matching
def norm(s):
    s = unicodedata.normalize("NFKD", s).lower()
    return "".join(c for c in s if c.isalnum())


PARTS = re.compile(r"[-\u2010-\u2015/'\u2019]")


def matches(words, candidates, phrase):
    """Every place the phrase appears as whole words, as lists of word indices."""
    key = norm(phrase)
    stream, owner, starts, ends = "", [], set(), set()
    for i in candidates:
        for part in PARTS.split(words[i][4]):
            t = norm(part)
            if t:
                starts.add(len(stream))
                stream += t
                owner += [i] * len(t)
                ends.add(len(stream))
    found, pos = [], stream.find(key) if key else -1
    while pos >= 0:
        if pos in starts and pos + len(key) in ends:
            found.append(sorted(set(owner[pos:pos + len(key)])))
        pos = stream.find(key, pos + 1)
    return found


def why_not(data, page, at, phrase):
    """What to tell the writer of notes.json when locate() found nothing usable."""
    if isinstance(at, float):
        return f"write unit ids as text, \"{at}\" not {at}"
    if not phrase or not 0 < page <= len(data["pages"]):
        return ""
    words = data["pages"][page - 1]["words"]
    homes = [uid for uid, u in data["units"].items() if u["page"] == page and matches(words, u["words"], phrase)]
    if str(at) == str(page) and len(matches(words, range(len(words)), phrase)) > 1:
        return f"it appears more than once on the page; use a unit id ({', '.join(homes)})"
    return f"it is in {', '.join(homes)}" if homes else ""


def locate(data, at, phrase):
    """-> (page_no, [word indices]). `at` is a unit id "3.12" or a page number.

    Nothing is guessed: a phrase must be whole words, inside the named unit (it may run on into the
    next one), and appear only once when only a page is named.
    """
    if isinstance(at, float):
        return None, []
    at = str(at)
    if at in data["units"]:
        u = data["units"][at]
        page, idx = u["page"], u["words"]
    elif at.isdigit() and 0 < int(at) <= len(data["pages"]):
        page = int(at)
        idx = list(range(len(data["pages"][page - 1]["words"])))
    else:
        return None, []
    if not phrase:
        return page, idx
    words = data["pages"][page - 1]["words"]
    if at not in data["units"]:
        found = matches(words, idx, phrase)
        return page, found[0] if len(found) == 1 else []
    found = matches(words, idx, phrase)
    if not found:  # runs past the sentence: it must still start inside it
        found = [m for m in matches(words, range(idx[0], len(words)), phrase) if m[0] in idx]
    return page, found[0] if found else []


def line_rects(data, page, idx):
    words = data["pages"][page - 1]["words"]
    rows = {}
    for i in idx:
        w = words[i]
        r = pymupdf.Rect(w[:4])
        key = (w[5], w[6])
        rows[key] = rows[key] | r if key in rows else r
    return sorted(rows.values(), key=lambda r: (r.y0, r.x0))


def blank_band(info):
    """Tallest horizontal strip of the page with no text: (top, bottom)."""
    best, y = (30, 30), 30
    for y0, y1 in sorted((w[1], w[3]) for w in info["words"]) + [(info["h"] - 10, info["h"])]:
        if y0 - y > best[1] - best[0]:
            best = (y, y0)
        y = max(y, y1)
    return best


def line_end(info, r):
    """Just past the last word on this row, or None when another column or cell is in the way."""
    mid = (r.y0 + r.y1) / 2
    end = r.x1
    for x0, x1 in sorted((w[0], w[2]) for w in info["words"] if w[1] <= mid <= w[3] and w[2] > r.x1):
        if x0 - end > COLUMN_GAP:
            return None
        end = max(end, x1)
    return (end + 4, mid)


def tag(ink, page, x, y, letter, colour):
    """A small lettered dot tying a note to its line when a leader line would cross text."""
    page.draw_circle((x, y), 5, color=colour, fill=(1, 1, 1), width=1)
    ink.write(page, x - ink.width(letter, 7.5) / 2, y - 7.5 * .62 * ink.k, [letter], 7.5, INK["black"])


# ---------------------------------------------------------------- pen marks
def star(page, cx, cy, r=5.5):
    pts = [pymupdf.Point(cx + (r if k % 2 == 0 else r * .42) * math.sin(k * math.pi / 5),
                         cy - (r if k % 2 == 0 else r * .42) * math.cos(k * math.pi / 5)) for k in range(10)]
    page.draw_polyline(pts + pts[:1], color=RED, fill=RED, width=.5)


def number(ink, page, cx, cy, label):
    page.draw_circle((cx, cy), 6.5, color=BLUE, fill=(1, 1, 1), width=1)
    size = 8.5 if len(label) < 2 else 7
    ink.write(page, cx - ink.width(label, size) / 2, cy - size * .62 * ink.k, [label], size, BLUE)


def margin_spot(taken, x, y):
    """Free position left of the text; step further left if another mark is there."""
    while x > 7 and any(abs(x - a) < 12 and abs(y - b) < 11 for a, b in taken):
        x -= 13
    x = max(x, 7)
    taken.append((x, y))
    return x


def pen_mark(ink, page, info, idx, rects, mark, taken):
    shape, first = mark.get("shape", "circle"), rects[0]
    blocks = {info["words"][i][5] for i in idx}
    left = min(w[0] for w in info["words"] if w[5] in blocks)
    mid = (first.y0 + first.y1) / 2
    whole = pymupdf.Rect(first)
    for r in rects[1:]:
        whole |= r
    if shape == "underline":
        for r in rects:
            page.draw_line((r.x0, r.y1 - .5), (r.x1, r.y1 - .5), color=BLUE, width=1.1)
    elif shape == "circle":
        for r in rects:  # a phrase that wraps gets one oval on each line
            page.draw_oval(r + (-4, -2.5, 4, 2.5), color=RED, width=1.2)
    elif shape == "player":
        for r in rects:
            page.draw_rect(r + (-2, -1, 2, 1), color=PURPLE, width=1.3)
    elif shape == "question":  # double underline: squares are reserved for players
        for r in rects:
            for dy in (-1.2, 1.2):
                page.draw_line((r.x0, r.y1 + dy - .5), (r.x1, r.y1 + dy - .5), color=RED, width=.9)
    elif shape == "cross":
        page.draw_line(first.tl, first.br, color=RED, width=1.6)
        page.draw_line(first.bl, first.tr, color=RED, width=1.6)
    elif shape == "bar":
        x = margin_spot(taken, left - 6, mid)
        page.draw_line((x, whole.y0), (x, whole.y1), color=BLUE, width=2.2)
    elif shape == "star":
        star(page, margin_spot(taken, left - 12, mid), mid)
    elif shape == "number":
        number(ink, page, margin_spot(taken, left - 12, mid), mid, str(mark.get("label", "1")))


# ---------------------------------------------------------------- margin layout
def place(items, top, bottom, gap=5):
    """Each item has want_y and h. Push down to avoid overlap, then up to stay on the page."""
    items.sort(key=lambda n: n["want"])
    y = top
    for n in items:
        n["y"] = max(n["want"], y)
        y = n["y"] + n["h"] + gap
    limit = bottom
    for n in reversed(items):
        n["y"] = min(n["y"], limit - n["h"])
        limit = n["y"] - gap
    return not items or items[0]["y"] >= top - .5


def draw_box(ink, page, x, y, w, title, lines, size):
    body = []
    for line in lines:
        body += ink.wrap(line, size, w - 14)
    h = ink.lh(size + 2) + len(body) * ink.lh(size) + 12
    page.draw_rect(pymupdf.Rect(x, y, x + w, y + h), color=INK["blue"], fill=(.99, .97, .86), width=.8)
    cy = ink.write(page, x + 7, y + 5, ink.wrap(title, size + 2, w - 14), size + 2, INK["red"])
    for line in body:
        cy = ink.write(page, x + 7, cy, [line], size, ink_of(line))
    return y + h


def legend_box(ink, page, x, y, spec, size, shapes=(), used=tuple(FILL), kept=False):
    w = MARGIN_W - 20
    colours = {**DEFAULT_LEGEND, **spec.get("colours", {})}
    rows = [(k, f"{k.title()} = {v}") for k, v in colours.items() if k in used]
    extra = ["Blue ink = my notes.", "Red ink FQ: = question I expect faculty to ask."] + spec.get("extra", [])
    if kept:
        extra.append("Highlights and comments already on the case are left as they were.")
    body = []
    for colour, text in rows:
        for k, line in enumerate(ink.wrap(text, size, w - 42)):
            body.append((colour if k == 0 else None, line, 28, INK["blue"]))
    for shape in [s for s in SHAPES if s in shapes]:
        for k, line in enumerate(ink.wrap(SHAPES[shape], size, w - 42)):
            body.append(("pen:" + shape if k == 0 else None, line, 28, BLUE))
    for text in extra:
        for line in ink.wrap(text, size, w - 14):
            body.append((None, line, 0, ink_of(text)))
    h = ink.lh(size + 2) + len(body) * ink.lh(size) + 14
    page.draw_rect(pymupdf.Rect(x, y, x + w, y + h), color=INK["blue"], fill=(.99, .97, .86), width=.8)
    cy = ink.write(page, x + 7, y + 5, ["HOW I'M MARKING THIS"], size + 2, INK["red"])
    for swatch, line, indent, col in body:
        if swatch and swatch.startswith("pen:"):
            shape, m = swatch[4:], cy + ink.lh(size) / 2
            if shape == "star":
                star(page, x + 18, m, 4.5)
            elif shape == "number":
                number(ink, page, x + 18, m, "1")
            elif shape == "underline":
                page.draw_line((x + 8, m + 4), (x + 28, m + 4), color=BLUE, width=1.1)
            elif shape == "bar":
                page.draw_line((x + 18, m - 5), (x + 18, m + 5), color=BLUE, width=2.2)
            elif shape == "circle":
                page.draw_oval(pymupdf.Rect(x + 8, m - 4.5, x + 28, m + 4.5), color=RED, width=1.1)
            elif shape == "player":
                page.draw_rect(pymupdf.Rect(x + 11, m - 5, x + 25, m + 5), color=PURPLE, width=1.3)
            elif shape == "question":
                for dy in (1, 3.5):
                    page.draw_line((x + 8, m + dy), (x + 28, m + dy), color=RED, width=.9)
            else:
                page.draw_line((x + 13, m - 4), (x + 23, m + 4), color=RED, width=1.4)
                page.draw_line((x + 13, m + 4), (x + 23, m - 4), color=RED, width=1.4)
        elif swatch:
            page.draw_rect(pymupdf.Rect(x + 7, cy + 2, x + 29, cy + size), color=None, fill=FILL[swatch])
        cy = ink.write(page, x + 7 + indent, cy, [line], size, col)
    return y + h


# ---------------------------------------------------------------- the case pages
def widen(doc, number_, drop_highlights=False):
    """Add the note margin to the right of a page. Highlights already there stay unless asked otherwise."""
    page = doc[number_]
    if drop_highlights:
        for annot in [a for a in page.annots() or [] if a.type[1] == "Highlight"]:
            page.delete_annot(annot)
    crop, top = page.cropbox, page.mediabox.y1
    box = pymupdf.Rect(crop.x0, top - crop.y1, crop.x1 + MARGIN_W, top - crop.y0)
    page.set_mediabox(box)
    page = doc[number_]
    page.wrap_contents()
    page.draw_rect(pymupdf.Rect(crop.width, 0, crop.width + MARGIN_W, crop.height), color=None, fill=(1, 1, 1))
    return page


def highlighted(page):
    """Areas already under a highlight."""
    out = []
    for a in page.annots() or []:
        if a.type[1] == "Highlight":
            v = a.vertices or []
            out += [pymupdf.Quad(v[i:i + 4]).rect for i in range(0, len(v) - 3, 4)] or [a.rect]
    return out


def covered(rects, old):
    """True when most of what we are about to highlight is highlighted already."""
    total = sum(r.get_area() for r in rects)
    hit = sum(max([(r & o).get_area() for o in old] or [0]) for r in rects)
    return total > 0 and hit / total > .5


# ---------------------------------------------------------------- solution pages
class Sheet:
    def __init__(self, ink, doc, w, h, label):
        self.ink, self.doc, self.w, self.h, self.label = ink, doc, w, h, label
        self.n, self.page = 0, None
        self.new()

    def new(self):
        self.n += 1
        self.page = p = self.doc.new_page(width=self.w, height=self.h)
        p.draw_line((62, 20), (62, self.h - 20), color=(.9, .45, .45), width=.8)
        self.ink.write(p, self.w - 110, 18, [f"{self.label} p.{self.n}"], 12, INK["blue"])
        self.y = 46

    def rule(self, y):
        self.page.draw_line((30, y), (self.w - 20, y), color=(.82, .86, .95), width=.5)

    def room(self, need):
        if self.y + need > self.h - 30:
            self.new()

    def text(self, s, size, colour, indent=0, bullet=False):
        lines = self.ink.wrap(s, size, self.w - 130 - indent)
        for k, line in enumerate(lines):
            self.room(size * 1.3)
            if bullet and k == 0:
                self.ink.write(self.page, 76 + indent - 12, self.y, ["-"], size, colour)
            self.y = self.ink.write(self.page, 76 + indent, self.y, [line], size, colour)
            self.rule(self.y + .8)

    def heading(self, s):
        self.room(50)
        self.y += 8
        self.text(s, 15, INK["red"])
        self.page.draw_line((76, self.y), (76 + min(self.ink.width(s, 15), self.w - 140), self.y),
                            color=INK["red"], width=.8)
        self.y += 4

    def table(self, head, rows, widths=None, size=11):
        total = self.w - 110
        widths = widths or [1] * len(head)
        cols = [total * v / sum(widths) for v in widths]

        def draw(cells, fill, colour):
            wrapped = [self.ink.wrap(c, size, cw - 8) for c, cw in zip(cells, cols)]
            h = max(len(w) for w in wrapped) * self.ink.lh(size) + 7
            x = 76
            for lines, cw in zip(wrapped, cols):
                self.page.draw_rect(pymupdf.Rect(x, self.y, x + cw, self.y + h), color=(.3, .4, .7),
                                    fill=fill, width=.6)
                self.ink.write(self.page, x + 4, self.y + 2, lines, size, colour)
                x += cw
            self.y += h

        def height(cells):
            return max(len(self.ink.wrap(c, size, cw - 8)) for c, cw in zip(cells, cols)) * self.ink.lh(size) + 7

        for k, row in enumerate(rows, 1):
            if height(row) + height(head) > self.h - 80:
                self.ink.problems.append(f"solution table row {k} is taller than a page; split or shorten it")
        self.room(height(head) + (height(rows[0]) if rows else 0))
        draw(head, (.93, .95, 1), INK["red"])
        for row in rows:
            if self.y + height(row) > self.h - 30:
                self.new()
                draw(head, (.93, .95, 1), INK["red"])
            draw(row, (.99, .97, .86), INK["blue"])
        self.y += 8


def solution_pages(ink, doc, blocks, w, h, label, class_notes):
    s = Sheet(ink, doc, w, h, label)
    for b in blocks:
        if "h" in b:
            s.heading(b["h"])
        elif "p" in b:
            s.text(b["p"], b.get("size", 12), ink_of(b["p"], b.get("ink")))
            s.y += 4
        elif "bullets" in b:
            for item in b["bullets"]:
                s.text(item, 12, ink_of(item, b.get("ink")), indent=14, bullet=True)
            s.y += 4
        elif "table" in b:
            t = b["table"]
            s.table(t["head"], t["rows"], t.get("widths"), t.get("size", 11))
        elif b.get("pagebreak"):
            s.new()
    if class_notes:
        s.room(90)
        s.heading("CLASS NOTES")
        y = s.y + 20
        while y < s.h - 30:
            s.rule(y)
            y += 20


# ---------------------------------------------------------------- checking notes.json
KEYS = {"file": {"legend", "pages", "solution", "solution_label", "class_notes", "story", "remove_old_highlights"},
        "page": {"highlights", "notes", "boxes", "marks", "stamps"},
        "highlights": {"at", "phrase", "colour", "note", "ink"},
        "notes": {"at", "phrase", "y", "text", "ink"},
        "boxes": {"title", "lines", "where", "y", "size"},
        "marks": {"at", "phrase", "shape", "label", "note", "ink"},
        "stamps": {"x", "y", "text", "size", "ink"}}
NEEDED = {"notes": ("text",), "boxes": ("lines",), "stamps": ("x", "y", "text")}


def check_spec(spec):
    """Misspelt or missing entries would otherwise be dropped without a word."""
    bad = []

    def keys(item, allowed, where):
        if not isinstance(item, dict):
            bad.append(f"{where} must be an object")
            return False
        for extra in sorted(set(item) - allowed):
            bad.append(f"{where}: unknown entry {extra!r}; use {', '.join(sorted(allowed))}")
        return True

    if not keys(spec, KEYS["file"], "notes file") or not isinstance(spec.get("pages", {}), dict):
        return bad or ["'pages' must be an object"]
    for no, page in spec.get("pages", {}).items():
        if not keys(page, KEYS["page"], f"page {no}"):
            continue
        for kind, items in page.items():
            if kind not in KEYS["page"]:
                continue
            if not isinstance(items, list):
                bad.append(f"page {no}: {kind!r} must be a list")
                continue
            for k, item in enumerate(items, 1):
                where = f"page {no} {kind} #{k}"
                if keys(item, KEYS[kind], where):
                    bad += [f"{where}: {need!r} is missing" for need in NEEDED.get(kind, ()) if need not in item]
    story = spec.get("story")
    if story and keys(story, {"title", "cast", "parts", "short"}, "story"):
        short = story.get("short")
        if short is None:
            if spec.get("solution"):
                bad.append("story: add 'short' (answer, because, say) so the student sees the answer first")
        elif keys(short, {"answer", "because", "say"}, "story short"):
            bad += [f"story short: {f!r} is missing" for f in ("answer", "because", "say") if not short.get(f)]
            if not isinstance(short.get("because", []), list):
                bad.append("story short: 'because' must be a list")
        if not story.get("title") or not story.get("parts"):
            bad.append("story: needs 'title' and 'parts'")
        for name, fields in (("cast", ("name", "role")), ("parts", ("h", "p"))):
            for k, item in enumerate(story.get(name, []), 1):
                if keys(item, set(fields), f"story {name} #{k}"):
                    bad += [f"story {name} #{k}: {f!r} is missing" for f in fields if f not in item]
    for k, block in enumerate(spec.get("solution", []), 1):
        where = f"solution block {k}"
        if not keys(block, {"h", "p", "bullets", "table", "pagebreak", "size", "ink"}, where):
            continue
        if len(set(block) & {"h", "p", "bullets", "table", "pagebreak"}) != 1:
            bad.append(f"{where}: give exactly one of h, p, bullets, table, pagebreak")
        table = block.get("table")
        if table is None or not keys(table, {"head", "rows", "widths", "size"}, f"{where} table"):
            continue
        head, rows = table.get("head"), table.get("rows")
        if not (isinstance(head, list) and head and isinstance(rows, list)):
            bad.append(f"{where}: a table needs 'head' and 'rows' lists")
            continue
        bad += [f"{where}: row {i} has {len(row)} cells, the header has {len(head)}"
                for i, row in enumerate(rows, 1) if len(row) != len(head)]
        if table.get("widths") and len(table["widths"]) != len(head):
            bad.append(f"{where}: 'widths' needs {len(head)} numbers")
    return bad


def story_pages(ink, doc, story, w, h):
    """The whole case told in order, placed before page 1 for a student short of time."""
    front = pymupdf.open()
    s = Sheet(ink, front, w, h, "Case story")
    s.text(story["title"], 17, RED)
    s.y += 4
    short = story.get("short")
    if short:
        rows = [(short["answer"], 13, RED)] + [(f"- {b}", 11.5, BLUE) for b in short["because"]]
        rows.append((f"Say this in class: {short['say']}", 11.5, INK["black"]))
        wrapped = [(line, size, col) for text, size, col in rows for line in ink.wrap(text, size, w - 130)]
        height = ink.lh(14) + sum(ink.lh(size) for _, size, _ in wrapped) + 14
        s.room(height)
        s.page.draw_rect(pymupdf.Rect(70, s.y, w - 30, s.y + height), color=RED, fill=(.99, .97, .86), width=1.2)
        y = ink.write(s.page, 80, s.y + 5, ["IF YOU READ ONLY THIS"], 14, RED)
        for line, size, col in wrapped:
            y = ink.write(s.page, 80, y, [line], size, col)
        s.y += height + 8
    cast = story.get("cast", [])
    if cast:
        s.heading("WHO'S WHO")
        col = (w - 110) / 2
        for i in range(0, len(cast), 2):
            row = []
            for person in cast[i:i + 2]:
                name_w = ink.width(person["name"], 11) + 8
                row.append((person["name"], name_w, ink.wrap(person["role"], 11, col - name_w - 14)))
            height = max(len(role) for _, _, role in row) * ink.lh(11) + 5
            s.room(height)
            for j, (name, name_w, role) in enumerate(row):
                x = 76 + j * col
                s.page.draw_rect(pymupdf.Rect(x, s.y - 1, x + name_w, s.y + ink.lh(11) - 1), color=PURPLE, width=1.2)
                ink.write(s.page, x + 4, s.y, [name], 11, BLUE)
                ink.write(s.page, x + name_w + 7, s.y, role, 11, BLUE)
            s.y += height
    s.heading("THE STORY")
    for i, part in enumerate(story["parts"], 1):
        s.room(ink.lh(13) + 2 * ink.lh(12))
        s.text(f"{i}. {part['h']}", 13, RED)
        s.text(part["p"], 12, BLUE, indent=14)
        s.y += 3
    doc.insert_pdf(front, start_at=0)
    return front.page_count


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--notes", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    a = ap.parse_args()

    work = Path(a.work)
    data = json.loads((work / "units.json").read_text(encoding="utf-8"))
    try:
        spec = json.loads(Path(a.notes).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        sys.exit(f"PROBLEM: cannot read {a.notes}: {e}")
    bad = check_spec(spec)
    if bad:
        for p in bad:
            print("PROBLEM:", p)
        sys.exit(2)
    src = pymupdf.open(data["pdf"])
    if Path(a.out).resolve() == Path(data["pdf"]).resolve():
        sys.exit("--out must not be the source PDF")
    for page in src:
        page.remove_rotation()

    # Work on the case itself, so the student's comments, links and bookmarks come along.
    ink, doc = Ink(), src
    problems, warnings = [], []
    counts = {"yellow": 0, "pink": 0, "blue": 0, "FQ": 0, "pen": 0, "notes": 0}
    pages = spec.get("pages", {})
    for key in pages:
        if not (key.isdigit() and 0 < int(key) <= len(data["pages"])):
            problems.append(f"page key {key!r} does not exist")

    shapes = {m.get("shape", "circle") for p in pages.values() for m in p.get("marks", [])}
    for bad in sorted(shapes - set(SHAPES)):
        problems.append(f"unknown mark shape {bad!r}; use one of {', '.join(SHAPES)}")
    if sum(m.get("shape") == "star" for p in pages.values() for m in p.get("marks", [])) > 3:
        warnings.append("more than 3 stars in the case - keep only the lines it turns on")
    if re.search(r'"(?:note|text|p)": *"GAP\b|"GAP:', json.dumps(spec)):
        problems.append("GAP notes are not used: turn each into a stated assumption or delete it")

    for no, info in enumerate(data["pages"], 1):
        W, H = info["w"], info["h"]
        page = widen(doc, no - 1, spec.get("remove_old_highlights", False))
        mine = highlighted(page)
        page.draw_line((W + 4, 20), (W + 4, H - 20), color=(.75, .75, .75), width=.8)
        spot = pages.get(str(no), {})
        mx, mw = W + 14, MARGIN_W - 20
        top, marked, notes = 20, set(), []
        if no == 1 and spec.get("legend", {}) is not False:
            used = {h.get("colour", "yellow") for p in pages.values() for h in p.get("highlights", [])}
            kept = not spec.get("remove_old_highlights") and any(highlighted(doc[i]) for i in range(len(data["pages"])))
            top = legend_box(ink, page, mx, 20, spec.get("legend", {}), 9.5, shapes, used, kept) + 8

        for box in spot.get("boxes", []):
            if box.get("where") == "bottom":
                low, high = blank_band(info)
                y = box.get("y", low + 10)
                end = draw_box(ink, page, 40, y, W - 70, box.get("title", ""), box["lines"], box.get("size", 10))
                if end > H - 8 or any(w[1] < end and w[3] > y for w in info["words"]):
                    problems.append(f"page {no}: box '{box.get('title')}' needs {end - y:.0f}pt, blank space is "
                                    f"{high - low:.0f}pt - shorten it or move it to the margin")
            else:
                top = draw_box(ink, page, mx, top, mw, box.get("title", ""), box["lines"],
                               box.get("size", 9.5)) + 8
                if top - 8 > H - 8:
                    problems.append(f"page {no}: margin box '{box.get('title')}' runs off the page; shorten it")

        for h in spot.get("highlights", []):
            colour = h.get("colour", "yellow")
            if colour not in FILL:
                problems.append(f"page {no}: unknown colour {colour!r}")
                continue
            pg, idx = locate(data, h.get("at", no), h.get("phrase"))
            if pg != no or not idx:
                problems.append(f"page {no}: not found at {h.get('at', no)}: {h.get('phrase', '(whole unit)')!r} "
                                f"{why_not(data, no, h.get('at', no), h.get('phrase'))}")
                continue
            rects = line_rects(data, pg, idx)
            if not covered(rects, mine):
                an = page.add_highlight_annot(quads=[r.quad for r in rects])
                an.set_colors(stroke=FILL[colour])
                an.set_opacity(.55)
                an.update()
                counts[colour] += 1
            marked.update(idx)
            if h.get("note"):
                r = rects[-1]
                notes.append({"text": h["note"], "want": rects[0].y0 - 3, "ink": h.get("ink"),
                              "from": line_end(info, r), "rect": r, "lead": LEADER[colour]})

        for n in spot.get("notes", []):
            pg, idx = locate(data, n.get("at", no), n.get("phrase"))
            r = None
            if "y" in n:
                want, frm = n["y"], None
            elif pg == no and idx:
                r = line_rects(data, pg, idx)[0]
                want, frm = r.y0 - 3, line_end(info, r)
            else:
                problems.append(f"page {no}: note anchor not found: {n.get('at')} {n.get('phrase', '')!r} "
                                f"{why_not(data, no, n.get('at', no), n.get('phrase'))}")
                continue
            notes.append({"text": n["text"], "want": want, "ink": n.get("ink"), "from": frm, "rect": r,
                          "lead": (.45, .45, .45)})

        taken = []
        for m in spot.get("marks", []):
            pg, idx = locate(data, m.get("at", no), m.get("phrase"))
            if pg != no or not idx:
                problems.append(f"page {no}: mark anchor not found: {m.get('phrase')!r} "
                                f"{why_not(data, no, m.get('at', no), m.get('phrase'))}")
                continue
            rects = line_rects(data, pg, idx)
            if m.get("shape", "circle") == "circle" and len(rects) > 2:
                problems.append(f"page {no}: circle spans {len(rects)} lines, shorten: {m.get('phrase')!r}")
                continue
            pen_mark(ink, page, info, idx, rects, m, taken)
            counts["pen"] += 1
            if m.get("note"):
                notes.append({"text": m["note"], "want": rects[0].y0 - 3, "ink": m.get("ink"),
                              "from": line_end(info, rects[-1]), "rect": rects[-1], "lead": (.45, .45, .45)})
        pens = sum(m.get("shape") != "player" for m in spot.get("marks", []))
        if pens > 10:
            warnings.append(f"page {no}: {pens} pen marks besides player squares - cut to about 8")

        for s in spot.get("stamps", []):
            if not (0 <= s["x"] < W + MARGIN_W - 5 and 0 <= s["y"] < H - 5):
                problems.append(f"page {no}: stamp {s['text']!r} is off the page ({s['x']}, {s['y']})")
                continue
            ink.write(page, s["x"], s["y"], [s["text"]], s.get("size", 10), ink_of(s["text"], s.get("ink")))

        seen = []
        for n in notes:  # a second note on the same spot sits under the first, without a second line
            if n["rect"] is None:
                continue
            if any(abs(n["rect"].y0 - r.y0) < 2 and (n["from"] == f and f is not None or n["rect"].intersects(r))
                   for r, f, _ in seen):
                first = next(m for r, f, m in seen if abs(n["rect"].y0 - r.y0) < 2
                             and (n["from"] == f and f is not None or n["rect"].intersects(r)))
                n["want"], n["from"], n["rect"] = first["want"] + .1, None, None
            else:
                seen.append((n["rect"], n["from"], n))
        blocked = sorted((n for n in notes if n["from"] is None and n["rect"] is not None),
                         key=lambda n: (n["rect"].y0, n["rect"].x0))
        for k, n in enumerate(blocked):
            n["tag"] = chr(97 + k % 26)
        for size in (11, 10, 9, 8.5):
            for n in notes:
                shown = f"({n['tag']}) {n['text']}" if "tag" in n else n["text"]
                n["lines"] = ink.wrap(shown, size, mw - 6)
                n["h"] = len(n["lines"]) * ink.lh(size)
            fits = place(notes, top, H - 14)
            if fits:
                break
        if not fits:
            problems.append(f"page {no}: margin notes do not fit ({len(notes)}); shorten or cut some")
        for n in notes:
            bottom = ink.write(page, mx + 6, n["y"], n["lines"], size, ink_of(n["text"], n["ink"]))
            if n["from"]:
                dot = (mx - 1, n["y"] + size * .6)
                page.draw_bezier(n["from"], (W - 40, n["from"][1]), (W - 20, dot[1]), dot,
                                 color=n["lead"], width=.7)
                page.draw_circle(dot, 2.2, color=n["lead"], fill=n["lead"])
            elif "tag" in n:
                tag(ink, page, n["rect"].x1 + 5, n["rect"].y0 - 1, n["tag"], n["lead"])
                page.draw_circle((mx + 1, n["y"] + size * .6), 2.2, color=n["lead"], fill=n["lead"])
            counts["notes"] += 1
            counts["FQ"] += n["text"].startswith("FQ")
            if len(n["text"].split()) > 55:
                warnings.append(f"page {no}: note over 55 words: {n['text'][:40]!r}")

        total = len(info["words"])
        words = [len(n["text"].split()) for n in notes]
        if total > 300 and (len(words) < 5 or sum(words) < 100):
            warnings.append(f"page {no}: margin too thin ({len(words)} notes, {sum(words)} words) - "
                            "give the facts and what follows from them")
        if total > 100:
            share = len(marked) / total
            if share > .35:
                warnings.append(f"page {no}: {share:.0%} highlighted - too much, cut the weakest")
            if not marked and not notes and not spot:
                warnings.append(f"page {no}: no marks at all - read it again")

    notes_page = spec.get("class_notes", True)
    if spec.get("solution") or notes_page:
        first = data["pages"][0]
        solution_pages(ink, doc, spec.get("solution") or [], first["w"] + MARGIN_W, first["h"],
                       spec.get("solution_label", "Solution" if spec.get("solution") else "Class notes"), notes_page)
    problems += ink.problems

    if spec.get("story"):
        first = data["pages"][0]
        used = story_pages(ink, doc, spec["story"], first["w"] + MARGIN_W, first["h"])
        if used > 2:
            warnings.append(f"case story runs to {used} pages - tighten it")
    else:
        warnings.append("no case story - add the 'story' block")
    if "player" not in shapes:
        warnings.append("no key players marked - square each at first mention")

    print(f"font: {ink.hand} | " + ", ".join(f"{k}={v}" for k, v in counts.items()) + f" | pages={doc.page_count}")
    if ink.missing:
        warnings.append(f"no font has these characters: {''.join(sorted(ink.missing))}")
    for w in warnings:
        print("warning:", w)
    for p in problems:
        print("PROBLEM:", p)

    if problems and not a.dry_run:
        print("No PDF written: fix the PROBLEM lines first.")
    elif not a.dry_run:
        try:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            doc.save(a.out, garbage=4, deflate=True)
        except Exception as e:  # open in a viewer, read-only folder, ...
            sys.exit(f"Could not write {a.out} (close it if it is open): {e}")
        preview = work / "preview"
        preview.mkdir(exist_ok=True)
        for old in preview.glob("*.png"):
            old.unlink()
        for i, page in enumerate(doc, 1):
            page.get_pixmap(dpi=80).save(preview / f"p{i:02d}.png")
        print(f"wrote {a.out}\nlook at every image in {preview}")
    sys.exit(2 if problems else 0)


if __name__ == "__main__":
    main()
