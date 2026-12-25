#!/usr/bin/env python3
"""Turn a case PDF into numbered sentence units plus word geometry.

Usage: python extract.py CASE.pdf --out WORKDIR [--ocr-lang eng]

Writes into WORKDIR:
  units.txt   what to read: "[page.n] sentence"
  units.json  word boxes per page (render.py highlights from these, never re-guesses)
  pages/*.png low-res page images, for exhibits and layout
"""
import argparse, json, re, subprocess, sys, tempfile
from pathlib import Path

try:
    import pymupdf
except ImportError:
    sys.exit("PyMuPDF missing: python -m pip install pymupdf")

SENT_END = re.compile(r'[.?!][\"\'”’)\]]*\d{0,2}$')
ABBREV = {"mr.", "mrs.", "ms.", "dr.", "prof.", "inc.", "ltd.", "co.", "corp.", "st.", "vs.",
          "e.g.", "i.e.", "etc.", "u.s.", "no.", "fig.", "jr.", "sr.", "rs."}


def without_rules(pix):
    """The page image with table borders painted out: the text reader skips cells that have them."""
    w, h, src = pix.width, pix.height, bytes(pix.samples)
    dark = src.translate(bytes(1 if v < 170 else 0 for v in range(256)))
    out, run = bytearray(src), re.compile(rb"\x01{60,}")

    def paint(at, length, step):
        for offset in (-2, -1, 0, 1, 2):  # the line and its soft edges
            start = at + offset * step[1]
            if start >= 0 and start + (length - 1) * step[0] < len(out):
                out[start:start + length * step[0]:step[0]] = b"\xff" * length

    for y in range(h):
        for m in run.finditer(dark, y * w, (y + 1) * w):
            paint(m.start(), m.end() - m.start(), (1, w))
    for x in range(w):
        for m in run.finditer(dark[x::w]):
            paint(x + m.start() * w, m.end() - m.start(), (w, 1))
    return pymupdf.Pixmap(pymupdf.csGRAY, w, h, bytes(out), False)


def read_image(pix, tmp):
    """One image through Windows' text reader -> lines of (rect in image pixels, word)."""
    png, out = Path(tmp) / "page.png", Path(tmp) / "page.json"
    pix.save(png)
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    str(Path(__file__).resolve().parent / "winocr.ps1"), "-Png", str(png), "-Out", str(out)],
                   check=True, capture_output=True, timeout=120)
    lines = json.loads(out.read_text(encoding="utf-8-sig"))
    return [[(pymupdf.Rect(*w[:4]), w[4]) for w in line] for line in lines if line]


def windows_ocr(page):
    """Words from Windows' own text recognition, shaped like page.get_text("words")."""
    pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    with tempfile.TemporaryDirectory() as tmp:
        lines = read_image(pix, tmp)
        clean = without_rules(pix)
        seen = [r for line in lines for r, _ in line]
        for line in read_image(pymupdf.Pixmap(clean, clean.width * 2, clean.height * 2, None), tmp):
            extra = [(r * .5, t) for r, t in line]  # table cells the first pass missed
            extra = [(r, t) for r, t in extra if not any(r.intersects(o) for o in seen)]
            if extra:
                lines.append(extra)
    k, blocks, words = 72 / 200, [], []
    boxed = [[(r * k, re.sub(r"(?<=\d)\(\)(?=\d)", "0", "0" if s == "o" else s)) for r, s in line] for line in lines]
    for line in sorted(boxed, key=lambda l: (min(r.y0 for r, _ in l), l[0][0].x0)):
        box = pymupdf.Rect(line[0][0])
        for r, _ in line[1:]:
            box |= r
        # a line continues the paragraph directly above it, otherwise it starts a new one
        for b in blocks:
            last = b[-1]
            if 0 <= box.y0 - last.y0 and box.y0 - last.y1 < .9 * last.height and box.x0 < last.x1 and box.x1 > last.x0:
                break
        else:
            b = []
            blocks.append(b)
        b.append(box)
        no = next(i for i, other in enumerate(blocks) if other is b)
        words += [(r.x0, r.y0, r.x1, r.y1, t, no, len(b) - 1, n) for n, (r, t) in enumerate(line)]
    return sorted(words, key=lambda w: (w[5], w[6], w[7]))


def page_words(page, lang):
    """-> (words, used_ocr, unreadable). word = [x0, y0, x1, y1, text, block, line]"""
    raw = page.get_text("words")
    ocr, unreadable, chars = False, False, sum(len(w[4]) for w in raw)
    # A scan often carries a typed licence line, so also look for a picture that fills the page.
    filled = any((pymupdf.Rect(i["bbox"]) & page.rect).get_area() > .5 * page.rect.get_area()
                 for i in page.get_image_info())
    if (chars < 60 and page.get_images()) or (filled and chars < 400):
        try:
            tp = page.get_textpage_ocr(language=lang, dpi=300, full=True)
            raw = page.get_text("words", textpage=tp)
            ocr = True
        except Exception as e:  # no Tesseract installed
            try:
                if sys.platform != "win32":
                    raise e
                found = windows_ocr(page)
                if sum(len(w[4]) for w in found) > chars:
                    raw, ocr = found, True
            except Exception as e2:
                unreadable = True
                print(f"  page {page.number + 1}: looks scanned and OCR is unavailable ({e2})", file=sys.stderr)
    return [[round(w[0], 2), round(w[1], 2), round(w[2], 2), round(w[3], 2), w[4], w[5], w[6]] for w in raw], ocr, unreadable


def sentences(words):
    """Split reading-order word indices at sentence ends and block boundaries."""
    out, cur = [], []
    for i, w in enumerate(words):
        if cur and w[5] != words[cur[-1]][5]:
            out.append(cur)
            cur = []
        cur.append(i)
        t = w[4]
        nxt = words[i + 1][4] if i + 1 < len(words) else ""
        if SENT_END.search(t) and t.lower() not in ABBREV and len(t.rstrip(".")) > 1 and not nxt[:1].islower():
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--out", required=True)
    ap.add_argument("--ocr-lang", default="eng")
    a = ap.parse_args()

    out = Path(a.out)
    (out / "pages").mkdir(parents=True, exist_ok=True)
    for old in (out / "pages").glob("p*.png"):
        old.unlink()
    doc = pymupdf.open(a.pdf)
    if doc.needs_pass:
        sys.exit("PDF is password protected: ask for an unlocked copy.")

    data = {"pdf": str(Path(a.pdf).resolve()), "pages": [], "units": {}}
    text, blank, ocred, existing, comments, unread = [], [], [], [], [], []
    for n, page in enumerate(doc, 1):
        page.remove_rotation()
        words, ocr, unreadable = page_words(page, a.ocr_lang)
        if unreadable:
            unread.append(n)
        if ocr:
            ocred.append(n)
        if not words:
            blank.append(n)
        data["pages"].append({"w": page.rect.width, "h": page.rect.height, "words": words})
        text.append(f"\n=== page {n} ===")
        for k, idx in enumerate(sentences(words), 1):
            uid = f"{n}.{k}"
            data["units"][uid] = {"page": n, "words": idx}
            text.append(f"[{uid}] " + " ".join(words[i][4] for i in idx))
        for an in page.annots() or []:
            kind, note = an.type[1], " ".join((an.info.get("content") or "").split())
            inside = []
            if kind == "Highlight":
                v = an.vertices or []
                quads = [pymupdf.Quad(v[i:i + 4]).rect for i in range(0, len(v) - 3, 4)] or [an.rect]
                inside = [i for i, w in enumerate(words)
                          if any(q.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) for q in quads)]
                existing.append(f"page {n}: {' '.join(words[i][4] for i in inside)}")
            if note and kind not in ("Link", "Popup", "Widget"):
                # nearest sentence: the one highlighted, else the one closest to the comment's icon
                def gap(i):
                    return abs((words[i][1] + words[i][3]) / 2 - an.rect.y0) * 4 + abs(words[i][0] - an.rect.x0) / 4
                near = inside[0] if inside else min(range(len(words)), key=gap, default=None)
                where = next((u for u, d in data["units"].items() if d["page"] == n and near in d["words"]), str(n))
                comments.append(f"page {n}, near [{where}]: {note}")
        page.get_pixmap(dpi=70).save(out / "pages" / f"p{n:02d}.png")

    if existing:
        text.append("\n=== highlights already in the PDF (they stay; do not highlight the same words again) ===")
        text += existing
    if comments:
        text.append("\n=== comments already in the PDF (answer any question the student asks in them) ===")
        text += comments
    (out / "units.txt").write_text("\n".join(text), encoding="utf-8")
    (out / "units.json").write_text(json.dumps(data), encoding="utf-8")
    print(f"{doc.page_count} pages, {len(data['units'])} units, {len(existing)} existing highlights, {len(comments)} comments -> {out}")
    if ocred:
        print(f"OCR used on pages {ocred}: check every figure and table cell against the page image; "
              "single digits are easily missed.")
    if blank:
        print(f"WARNING no readable text on pages {blank} (cover art, or a scan that could not be read).")
    if unread:
        print(f"PROBLEM: pages {unread} look scanned and could not be read. Ask for a text PDF or install "
              "Tesseract; do not guess their content.")
        sys.exit(3)


if __name__ == "__main__":
    main()
