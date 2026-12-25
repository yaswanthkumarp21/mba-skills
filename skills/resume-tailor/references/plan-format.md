# plan.json

One JSON object. The script refuses unknown fields, so a typo cannot be lost silently.

| Field | What goes in |
|---|---|
| `company`, `role` | From the JD |
| `family` | consulting, finance, marketing, sales, strategy, general management, operations, product, analytics, technology consulting, hr, other |
| `mode` | `approved`: wording locked, only pick, order, bold and swap in approved lines. `free`: rewording allowed |
| `requirements` | 6 to 12 of `{need, kind: must/nice, terms: ["words a reader would look for"], match: direct/transferable/gap, evidence: ["U12"], note}` |
| `edits` | `{id, text, bold: [phrases], evidence: ["U30","P2","F1"], use_case, why, equivalent}`. Leave out `text` to change bold only. `evidence` is for facts beyond the old line itself |
| `insert` | `{after: "U7", text, evidence, use_case, why}`: a new bullet after an existing one, in its style |
| `drop` | `["U14"]`: bullets to remove. A date beside a bullet goes with it |
| `order` | `[["U8","U6","U7"]]`: new order of bullets in the same list. Dates beside them move too |
| `pool` | `{id: "P1", text, section, approved: true/false}`: lines from the master CV, pool sheet or other CV versions. `approved` only if the student says it is |
| `confirmed` | `{id: "F1", text}`: what the student told you in chat, in their words |
| `gaps` | `{need, say}`: every must-have marked gap, and an honest answer if asked |
| `defend` | `{line, question, answer}`: 4 to 6 likely probes on the changed lines. `answer` holds only facts the student has given; otherwise say what to prepare |

`equivalent` is for using the JD's term when the student did the same thing under another name: `{"stakeholder management": "coordinated with 4 departments"}`. The right side must be words that appear in the evidence. It is printed in the changes file so the student can judge it. Do not use it for tools, certificates or methods: Excel is not Power BI.

## What the script blocks

A number, unit or proper name not in the evidence; a JD term with no evidence; "Led", "Managed", "Launched" and similar when the evidence shows a smaller part; edits to employers, titles, degrees, scores, dates and headings; a new result, role, team or scale word, or a tool, that the evidence lacks; dropping "assisted" or "helped"; moving a line into another job or project; locked wording; over-long lines; the same line twice; a must-have gap left unsaid.

The evidence for an edit is the old line plus the ids you list. Never add a made-up `confirmed` entry to get past a check.

## Only a PDF, scan or notes: build

Use `source_files` (paths to what the student gave) and `cv`, with `build` instead of `apply`:

```json
{"company":"...","role":"...","family":"finance","mode":"free","source_files":["old.pdf"],
 "cv":{"name":"...","contact":"...","sections":[
  {"title":"Experience","items":[{"left":"Company, Title","right":"Apr 2026 - Jun 2026","bullets":["..."]}]},
  {"title":"Education","items":[{"left":"MBA, College","right":"2027","text":"CGPA 3.2/4"}]}]}}
```

Every word is checked against those files plus `pool` and `confirmed`.
