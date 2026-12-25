#!/usr/bin/env python3
"""Pull the text out of course material: .docx, .pptx, .xlsx, .csv, .txt and .md. Standard library only.

Usage: python read_material.py FILE_OR_FOLDER [...] [--out TEXTFILE]
"""
from __future__ import annotations

import argparse
import datetime
import posixpath
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
MAX_PART = 50_000_000  # bytes; a larger XML part is not a normal course file
MARKER = "[read_material.py output]"  # first line of --out files, so they are not read back as material
MOVED_FROM = W + "moveFrom"  # the old position of text moved with tracked changes
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
# Word's "Insert symbol" stores a Greek letter as a Latin one in the Symbol font.
GREEK = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
                 "ΑΒΧΔΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖαβχδεφγηιϕκλμνοπθρστυϖωξψζ"))
UNKNOWN_SYMBOL = "[symbol]"
HINTS = {
    ".doc": "old Word format: save it as .docx and try again",
    ".ppt": "old PowerPoint format: save it as .pptx and try again",
    ".xls": "old Excel format: save it as .xlsx and try again",
}
# Claude can open these itself, so they do not count as a failure.
FOR_READ_TOOL = (".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp")


class MaterialError(Exception):
    """A file that cannot be read, with a message for the student."""


def _xml(archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
    if archive.getinfo(name).file_size > MAX_PART:
        raise MaterialError(f"{name} inside the file is too large to read")
    root = ElementTree.fromstring(archive.read(name))
    # A "fallback" is a second copy of a text box or equation for old programs.
    for parent in list(root.iter()):
        for child in [c for c in parent if c.tag in (FALLBACK, MOVED_FROM)]:
            parent.remove(child)
    return root


def _math(node: ElementTree.Element) -> str:
    """An equation as one line of plain text, such as sqrt((2DS)/(H))."""
    kind = node.tag.removeprefix(M)
    if kind == "t":
        return node.text or ""
    if kind.endswith("Pr"):
        return ""

    def part(name: str) -> str:
        return "".join(_math(child) for child in node.findall(M + name))

    def setting(name: str, default: str) -> str:
        found = node.find(f"{M}{kind}Pr/{M}{name}")
        return default if found is None else found.get(M + "val", "")

    def script(mark: str, name: str) -> str:
        value = part(name)
        return f"{mark}({value})" if value else ""

    if kind == "func":
        argument = part("e")
        if not argument.startswith("("):
            argument = f"({argument})"
        return part("fName") + argument
    if kind == "f":
        return f"({part('num')})/({part('den')})"
    if kind == "rad":
        degree = part("deg")
        root = f"root[{degree}]" if degree else "sqrt"
        return f"{root}({part('e')})"
    if kind in ("sSup", "sSub", "sSubSup"):
        return part("e") + script("_", "sub") + script("^", "sup")
    if kind == "sPre":
        return script("_", "sub") + script("^", "sup") + part("e")
    if kind in ("limLow", "limUpp"):
        return part("e") + script("_" if kind == "limLow" else "^", "lim")
    if kind == "nary":
        symbol = setting("chr", "\u222b")
        return symbol + script("_", "sub") + script("^", "sup") + f"({part('e')})"
    if kind == "d":
        inner = setting("sepChr", "|").join(_math(e) for e in node.findall(M + "e"))
        return setting("begChr", "(") + inner + setting("endChr", ")")
    if kind == "acc":
        return f"({part('e')})" + setting("chr", "\u0302")
    if kind == "bar":
        return f"bar({part('e')})"
    separator = {"m": "; ", "mr": ", ", "eqArr": "; "}.get(kind, "")
    return separator.join(_math(child) for child in node if not child.tag.endswith("Pr"))


def _symbol(node: ElementTree.Element) -> str:
    """A character inserted from a symbol font."""
    try:
        code = int(node.get(W + "char", ""), 16) & 0xFF
    except ValueError:
        return UNKNOWN_SYMBOL
    if node.get(W + "font", "").lower() != "symbol":
        return UNKNOWN_SYMBOL
    return GREEK.get(chr(code), UNKNOWN_SYMBOL)


def _text(node: ElementTree.Element, namespace: str) -> str:
    """Text inside one paragraph. A nested paragraph (text box) is listed on its own."""
    if node.tag == M + "oMath":
        return _math(node)
    if node.tag == namespace + "t":
        return node.text or ""
    if node.tag in (namespace + "tab", namespace + "br"):
        return " "
    if node.tag == W + "noBreakHyphen":
        return "-"
    if node.tag == W + "sym":
        return _symbol(node)
    text = "".join(_text(child, namespace) for child in node if child.tag != namespace + "p")
    if node.tag == namespace + "r":
        return _raised(node, namespace, text)
    return text


def _raised(run: ElementTree.Element, namespace: str, text: str) -> str:
    """Keep superscript and subscript visible, so 10 to the power 6 is not read as 106."""
    if namespace == W:
        found = run.find(f"{W}rPr/{W}vertAlign")
        value = "" if found is None else found.get(W + "val", "")
        mark = {"superscript": "^", "subscript": "_"}.get(value)
    else:
        found = run.find(A + "rPr")
        try:
            shift = int(found.get("baseline", "0")) if found is not None else 0
        except ValueError:
            shift = 0
        mark = "^" if shift > 0 else "_" if shift < 0 else None
    if not mark or not text.strip() or text.strip().lower() in ("st", "nd", "rd", "th", "tm"):
        return text
    return f"{mark}({text})"


def _children(node: ElementTree.Element, tag: str):
    """The nearest descendants with this tag, looking through wrappers but not inside one another."""
    for child in node:
        if child.tag == tag:
            yield child
        else:
            yield from _children(child, tag)


def _walk(node: ElementTree.Element, namespace: str) -> list[str]:
    """Paragraphs in document order. A table gives one line per row, so columns stay aligned."""
    if node.tag == namespace + "tbl":
        lines = []
        for row in _children(node, namespace + "tr"):
            cells = []
            for cell in _children(row, namespace + "tc"):
                parts = [line for child in cell for line in _walk(child, namespace) if line]
                cells.append(parts)
                span = cell.find(f"{namespace}tcPr/{namespace}gridSpan")
                if span is not None:
                    cells += [[] for _ in range(int(span.get(namespace + "val", "1")) - 1)]
            if len(cells) == 1:
                lines += cells[0]  # a one-column layout box keeps its own paragraphs
            elif any(cells):
                lines.append(" | ".join(" ".join(parts) for parts in cells))
        return lines
    lines = []
    if node.tag == namespace + "p":
        lines.append(_text(node, namespace).strip())
    for child in node:
        lines += _walk(child, namespace)
    return lines


def _lines(root: ElementTree.Element, namespace: str, found: Counter) -> list[str]:
    """One line per paragraph or table row."""
    found["equations"] += sum(1 for _ in root.iter(M + "oMath"))
    found["lists"] += sum(1 for tag in (W + "numPr", A + "buAutoNum") for _ in root.iter(tag))
    lines = [re.sub("[\ue000-\uf8ff]", UNKNOWN_SYMBOL, line).strip() for line in _walk(root, namespace)]
    found["symbols"] += sum(line.count(UNKNOWN_SYMBOL) for line in lines)
    return [line for line in lines if line]


def _docx(archive: zipfile.ZipFile, found: Counter) -> str:
    """Headers first (exam papers often put marks and time there), then the body, then notes."""
    names = archive.namelist()

    def extra(label: str, pattern: str) -> list[str]:
        lines = []
        for name in sorted(n for n in names if re.fullmatch(pattern, n)):
            for line in _lines(_xml(archive, name), W, found):
                if not line.isdigit() and line not in lines:  # page numbers and repeats
                    lines.append(line)
        return [f"[{label}]", *lines] if lines else []

    header = extra("Header", r"word/header\d*\.xml")
    body = _lines(_xml(archive, "word/document.xml"), W, found)
    after = (extra("Footer", r"word/footer\d*\.xml") + extra("Footnotes", r"word/footnotes\.xml")
             + extra("Endnotes", r"word/endnotes\.xml"))
    if header:
        header.append("[Body]")
    return "\n".join(header + body + after)


def _unread_warnings(names: list[str]) -> list[str]:
    """Say what is in the file that text extraction cannot see."""
    counts = {
        "picture": sum(1 for n in names if "/media/" in n),
        "chart": sum(1 for n in names if re.search(r"/charts/chart\d+\.xml$", n)),
        "diagram": sum(1 for n in names if re.search(r"/diagrams/data\d+\.xml$", n)),
    }
    return [f"{count} {kind}{'s' if count > 1 else ''} not read" for kind, count in counts.items() if count]


def _content_warnings(found: Counter) -> list[str]:
    """Say what was read but may have lost something on the way."""
    warnings = []
    count = found["hidden"]
    if count:
        warnings.append(f"{count} hidden slide{'s' if count > 1 else ''} or sheet(s), marked as hidden: "
                        "they may be out of date")
    count = found["formulas"]
    if count:
        warnings.append(f"{count} formula cell(s) with no saved value: open and save the file in Excel, "
                        "or calculate them yourself")
    count = found["equations"]
    if count:
        warnings.append(f"{count} equation{'s' if count > 1 else ''} turned into plain text: "
                        "check each formula against the original file")
    count = found["symbols"]
    if count:
        warnings.append(f"{count} symbol{'s' if count > 1 else ''} not recognised and shown as {UNKNOWN_SYMBOL}: "
                        "check the original file")
    if found["lists"]:
        warnings.append("automatic list numbers and labels are not read (the text beside them is)")
    return warnings


def _notes(archive: zipfile.ZipFile, slide: str, found: Counter) -> list[str]:
    rels = f"ppt/slides/_rels/{posixpath.basename(slide)}.rels"
    if rels not in archive.namelist():
        return []
    for relation in _xml(archive, rels):
        if relation.get("Type", "").endswith("/notesSlide"):
            target = posixpath.normpath(posixpath.join("ppt/slides", relation.get("Target", "")))
            if target in archive.namelist():
                # A notes page also holds the slide number as its own paragraph.
                return [line for line in _lines(_xml(archive, target), A, found) if not line.isdigit()]
    return []


def _ordered(archive: zipfile.ZipFile, main: str, item: str) -> list[tuple[str, ElementTree.Element]]:
    """Slides or sheets in on-screen order, as (file name, entry in the main part)."""
    names = archive.namelist()
    folder, base = posixpath.split(main)
    rels = f"{folder}/_rels/{base}.rels"
    if main not in names or rels not in names:
        return []
    targets = {r.get("Id"): r.get("Target", "") for r in _xml(archive, rels)}
    ordered = []
    for entry in _xml(archive, main).iter(item):
        target = targets.get(entry.get(R + "id"), "")
        name = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
        if name in names:
            ordered.append((name, entry))
    return ordered


def _numbered(names: list[str], pattern: str) -> list[str]:
    matches = [(int(m.group(1)), n) for n in names if (m := re.fullmatch(pattern, n))]
    return [n for _, n in sorted(matches)]


def _pptx(archive: zipfile.ZipFile, found: Counter) -> str:
    listed = _ordered(archive, "ppt/presentation.xml",
                      "{http://schemas.openxmlformats.org/presentationml/2006/main}sldId")
    slides = [name for name, _ in listed] or _numbered(archive.namelist(), r"ppt/slides/slide(\d+)\.xml")
    if not slides:
        raise MaterialError("no slides found")
    blocks = []
    for number, name in enumerate(slides, 1):
        root = _xml(archive, name)
        hidden = root.get("show") in ("0", "false")
        found["hidden"] += hidden
        lines = [f"[Slide {number}{', hidden' if hidden else ''}]", *_lines(root, A, found)]
        lines += [f"Notes: {note}" for note in _notes(archive, name, found)]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _number_formats(archive: zipfile.ZipFile) -> list[str]:
    """For each cell style: "percent", "date" or ""."""
    if "xl/styles.xml" not in archive.namelist():
        return []
    root = _xml(archive, "xl/styles.xml")
    custom = {f.get("numFmtId"): f.get("formatCode", "") for f in root.iter(S + "numFmt")}
    kinds = []
    for style in root.findall(f"{S}cellXfs/{S}xf"):
        number = style.get("numFmtId", "0")
        # Quoted words, [colour] tags and escaped characters are decoration, not date letters.
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.|_.', "", custom.get(number, "")).lower()
        if number in ("9", "10") or "%" in code:
            kinds.append("percent")
        elif number.isdigit() and (14 <= int(number) <= 22 or 45 <= int(number) <= 47) \
                or (code != "general" and re.search(r"[ymdhs]", code)):
            kinds.append("date")
        else:
            kinds.append("")
    return kinds


def _formatted(value: str, kind: str, date1904: bool) -> str:
    """Show a stored number the way the student sees it in Excel."""
    try:
        number = float(value)
        if kind == "percent":
            return f"{number * 100:.10g}%"
        if kind == "date":
            start = datetime.datetime(1904, 1, 1) if date1904 else datetime.datetime(1899, 12, 30)
            moment = start + datetime.timedelta(seconds=round(number * 86400))
            if 0 <= number < 1:
                return moment.strftime("%H:%M")
            return moment.strftime("%Y-%m-%d" if number.is_integer() else "%Y-%m-%d %H:%M")
    except (ValueError, OverflowError):
        pass
    return value


def _xlsx(archive: zipfile.ZipFile, found: Counter) -> str:
    """Cell values sheet by sheet, as last saved by the spreadsheet program."""
    names = archive.namelist()
    shared = []
    if "xl/sharedStrings.xml" in names:
        for item in _xml(archive, "xl/sharedStrings.xml").findall(S + "si"):
            shared.append("".join(t.text or "" for t in item.iter(S + "t")))
    formats = _number_formats(archive)
    date1904 = False
    if "xl/workbook.xml" in names:
        properties = _xml(archive, "xl/workbook.xml").find(S + "workbookPr")
        date1904 = properties is not None and properties.get("date1904") in ("1", "true")
    sheets = [(name, entry.get("name", ""), entry.get("state", "visible") != "visible")
              for name, entry in _ordered(archive, "xl/workbook.xml", S + "sheet") if "worksheets/" in name]
    sheets = sheets or [(name, "", False) for name in _numbered(names, r"xl/worksheets/sheet(\d+)\.xml")]
    blocks = []
    for number, (name, title, hidden) in enumerate(sheets, 1):
        found["hidden"] += hidden
        label = f"Sheet {number}" + (f": {title}" if title else "") + (", hidden" if hidden else "")
        lines = [f"[{label}]"]
        for row in _xml(archive, name).iter(S + "row"):
            cells = []
            for cell in row.findall(S + "c"):
                kind, value = cell.get("t"), cell.findtext(S + "v")
                if kind == "s" and value is not None:
                    value = shared[int(value)]
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iter(S + "t"))
                elif kind == "b" and value is not None:
                    value = "TRUE" if value == "1" else "FALSE"
                elif kind in (None, "n") and value:
                    style = int(cell.get("s", "0"))
                    value = _formatted(value, formats[style] if style < len(formats) else "", date1904)
                formula = cell.find(S + "f")
                if value in (None, "") and formula is not None:
                    found["formulas"] += 1
                    value = f"[no saved value, formula ={formula.text or '(shared)'}]"
                if value not in (None, ""):
                    cells.append(f"{cell.get('r', '')}={value}")
            if cells:
                lines.append(" | ".join(cells))
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _own_output(path: Path) -> bool:
    if path.suffix.lower() != ".txt":
        return False
    try:
        with path.open("rb") as handle:
            return handle.read(len(MARKER) + 3).removeprefix(b"\xef\xbb\xbf").startswith(MARKER.encode())
    except OSError:
        return False


def expand(paths: list[Path]) -> list[Path]:
    """Replace each folder by the files inside it, skipping hidden, lock and output files."""
    found = []
    for path in paths:
        if not path.is_dir():
            found.append(path)
            continue
        found += sorted(
            f for f in path.rglob("*")
            if f.is_file() and not any(part.startswith((".", "~$")) or part == "exam-blueprint"
                                       for part in f.relative_to(path).parts)
            and not _own_output(f)
        )
    return found


def _plain(path: Path) -> tuple[str, list[str]]:
    data = path.read_bytes()
    warnings = []
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
            warnings.append("not saved as UTF-8, so check symbols such as currency and formulas")
    if "\x00" in text:
        warnings.append("unreadable characters found: save it as UTF-8 and try again")
    return "\n".join(text.splitlines()).strip(), warnings


def extract(path: Path) -> tuple[str, list[str]]:
    """Return the text of one file and warnings about content that was not read."""
    suffix = path.suffix.lower()
    if not path.exists():
        raise MaterialError("not found")
    if suffix in FOR_READ_TOOL:
        raise MaterialError(f"open it with the Read tool: {path.resolve()}")
    if suffix in HINTS:
        raise MaterialError(HINTS[suffix])
    if suffix not in (".docx", ".pptx", ".xlsx", ".csv", ".txt", ".md"):
        raise MaterialError(f"file type {suffix or '(none)'} is not supported")
    found: Counter = Counter()
    try:
        if suffix in (".txt", ".md", ".csv"):
            return _plain(path)
        with zipfile.ZipFile(path) as archive:
            if suffix == ".xlsx":
                text = _xlsx(archive, found)
            elif suffix == ".docx":
                text = _docx(archive, found)
            else:
                text = _pptx(archive, found)
            warnings = _unread_warnings(archive.namelist()) + _content_warnings(found)
    except FileNotFoundError as error:
        raise MaterialError("file not found") from error
    except (OSError, KeyError, RuntimeError, LookupError, ValueError,
            zipfile.BadZipFile, ElementTree.ParseError) as error:
        raise MaterialError(f"could not read it, the file may be damaged or password protected ({error})") from error
    return text, warnings


def _save_new(path: Path, text: str) -> Path:
    """Write to path, or to path-2, path-3 and so on, never over an existing file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    target, number = path, 1
    while True:
        try:
            with target.open("x", encoding="utf-8") as handle:
                handle.write(text)
            return target
        except FileExistsError:
            number += 1
            target = path.with_name(f"{path.stem}-{number}{path.suffix}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, help="write the text here instead of the screen")
    args = parser.parse_args(argv)
    blocks, failed, deferred = [], False, []
    folders = [p for p in args.files if p.is_dir()]
    files = expand(args.files)
    for path in files:
        # Name each file by its place in the course folder, so same names stay apart.
        name = next((path.relative_to(f).as_posix() for f in folders if path.is_relative_to(f)), path.name)
        try:
            text, warnings = extract(path)
        except MaterialError as error:
            print(f"NOT READ {name}: {error}", file=sys.stderr)
            if path.exists() and path.suffix.lower() in FOR_READ_TOOL:
                deferred.append(f"{name}: {path.resolve()}")
            else:
                failed = True
            continue
        if not text:
            warnings.append("no text found (scanned or picture-only file?)")
        for warning in warnings:
            print(f"WARNING {name}: {warning}", file=sys.stderr)
        blocks.append(f"=== {name} ===\n{text}")
    if not files:
        print("No files found to read. Check the folder path.", file=sys.stderr)
        return 1
    if deferred:
        print(f"{len(deferred)} file(s) above still need to be opened with the Read tool.", file=sys.stderr)
    result = "\n\n".join(blocks)
    if args.out and deferred:  # so the text file is complete even when it holds no text
        result = "\n\n".join([*blocks, "\n".join(["=== Not extracted: open these with the Read tool ===", *deferred])])
    if args.out and result:
        try:
            saved = _save_new(args.out, f"{MARKER}\n\n{result}\n")
        except OSError as error:
            print(f"Could not write {args.out.name}: {error}", file=sys.stderr)
            return 2
        later = f"; {len(deferred)} file(s) listed there to open with the Read tool" if deferred else ""
        print(f"Wrote {saved}: text of {len(blocks)} file(s), {len(result)} characters{later}")
    elif result:
        print(result)
    return 1 if failed else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
