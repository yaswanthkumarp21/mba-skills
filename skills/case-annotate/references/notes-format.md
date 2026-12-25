# notes.json format

One file per case. `render.py` rebuilds the PDF from the source every time, so edit and re-run freely.

```json
{
  "legend": {"colours": {"blue": "framework hooks (named mode only)"},
             "extra": ["Abbrev: CQ = cultural intelligence", "Case = Session 7"]},
  "pages": {
    "1": {
      "highlights": [
        {"at": "1.3", "phrase": "the first month she started", "colour": "yellow",
         "note": "New joiner: low status for this decision."},
        {"at": "1.7", "colour": "pink", "note": "FQ: Why did nobody answer for three months?"}
      ],
      "notes": [
        {"at": "1.2", "text": "Session 10: Intercultural Negotiations."},
        {"y": 600, "text": "Deadline is the real constraint: two weeks."}
      ],
      "boxes": [{"title": "Case at a glance", "lines": ["Who: ...", "Decision: ..."]}],
      "marks": [
        {"at": "1.2", "phrase": "Jane Doe", "shape": "player"},
        {"at": "1.4", "phrase": "whether to accept the offer", "shape": "question"},
        {"at": "1.7", "shape": "number", "label": "1", "note": "Cause 1: nobody owns the reply."},
        {"at": "1.9", "phrase": "47 per cent", "shape": "circle"}
      ],
      "stamps": [{"x": 210, "y": 340, "text": "47%"}]
    }
  },
  "story": {
    "title": "Case name: the story in one page",
    "short": {"answer": "Do not sign as offered.", "because": ["Reason with a figure", "Second reason", "Third reason"],
              "say": "One sentence the student can say aloud if cold-called."},
    "cast": [{"name": "Jane Doe", "role": "new manager; has to decide"}],
    "parts": [{"h": "How it began", "p": "Two to four connected sentences."}]
  },
  "solution_label": "Solution",
  "class_notes": true,
  "solution": [
    {"h": "1. THE SITUATION IN ONE LINE"},
    {"p": "..."},
    {"bullets": ["...", "..."]},
    {"table": {"head": ["Option", "For", "Against"], "widths": [2, 3, 3],
               "rows": [["A. ...", "...", "..."]]}},
    {"pagebreak": true}
  ]
}
```

## Fields

| Field | Meaning |
|---|---|
| page key | page number as a string, counting the PDF's pages from 1 |
| `at` | unit id from `units.txt`, as text (`"3.12"`, never `3.12`), or a page number when the phrase appears only once on that page |
| `phrase` | exact whole words from the case, starting in the `at` unit. Omit to highlight the whole unit. Punctuation, case and line breaks are ignored in matching |
| `colour` | `yellow`, `pink`, `blue` |
| `note` / `text` | margin note. Starting with `FQ:` makes it red, anything else blue. `GAP:` notes are rejected |
| `y` | place a note at a height in points (page top = 0) when it has no anchor |
| `boxes[].where` | omit = in the margin; `"bottom"` = across the blank lower part of a case page (optional `y`) |
| `marks` | pen marks: `shape` is `player`, `question`, `number` (with `label`), `circle`, `underline`, `bar`, `star` or `cross`; optional `note`. See note-craft.md for when to use each |
| `stamps` | free text on the page, e.g. values written on chart bars (read `x`,`y` off the page image; page image is 70 dpi, so points = pixels x 72/70) |

Where another column or table cell sits between a line and the margin, the script ties the note to the line with a small letter instead of a leader line.

The output is the case PDF itself, so comments, links, bookmarks and highlights already there stay. Where one of your highlights falls on words already highlighted, only your note is added. The legend says the earlier marks were kept, so do not add that line yourself. Set `"remove_old_highlights": true` only when the user asks to have them replaced or recoloured.

`story.short` is required whenever there is a solution: it prints as a box at the top of the story page.

Use plain JSON. Escape double quotes inside strings, or use single quotes in note text.
