# brief.json

UTF-8 JSON. Unknown or misspelt fields are reported, not ignored.

| Field | Content | Limit |
|---|---|---|
| `company` | Name as the student would say it | |
| `entity` | Which entity is hiring, listing and ticker, headquarters | 20 words |
| `lens` | `consulting`, `finance`, `marketing`, `strategy` or `hr` | |
| `role` | Role and round if known | 12 words |
| `date` | Date researched, `YYYY-MM-DD` | |
| `one_line` | The one thing to remember: a sentence with a tension ("growing, but...") | 30 words |
| `money` | `{"text", "split": [{"label","pct"}], "split_label", "src"}` How it earns. `split` only when published; must add to 100 (add "Other") | text 45 words, 2-5 slices |
| `numbers` | `[{"label","value","period","note","src"}]` `note` = change or meaning | 4-6 items, note 10 words |
| `news` | `[{"date","what","so_what","src"}]` newest first | 3-4 items, 24 words each part |
| `rivals` | `[{"name","vs","src"}]` one real difference each | 2-3 items, 20 words, `src` required |
| `lens_points` | `[{"head","text","src"}]` from the lens guide | 4-5 items, 35 words |
| `come_in` | `{"problem","view","src"}` | 45 words each |
| `questions` | `[{"q","angle"}]` likely questions; `angle` = how to answer, not a script | 3-4 items, angle 28 words |
| `ask` | `["..."]` questions for the interviewer | 2-3 items, 25 words |
| `your_angle` | From the CV only; else leave out | 45 words |
| `cv_facts` | Numbers from the CV used in `your_angle` or elsewhere | |
| `careful` | `["..."]` could not verify, sources clash, or easy to get wrong | 1-4 items, 25 words |
| `calc` | `[{"result":"28%","how":"5,600 / 20,035"}]` for figures you worked out | |
| `sources` | `[{"id","publisher","title","url","date","opened","evidence":[...]}]` | |

`src` is a list of source ids. `evidence` holds the figures and facts you will use, as that source states them, in short notes (not pasted paragraphs). `date` of a source: `YYYY-MM-DD`, `YYYY-MM` or `YYYY`; if the page has none, `"undated"`.

## What the renderer checks
- Every figure on the page appears in the evidence of the sources cited beside it, in `calc`, or in `cv_facts`. Years, quarters, day-and-month dates and plain counts up to 12 are exempt. A unit or currency that differs from the evidence (cr and lakh, ₹ and $) is blocked.
- A `CHECK:` on names or wording the cited evidence never mentions: open the source again. Events and partnerships need the same proof as figures.
- `numbers`, `news` and `lens_points` cite at least one source with `"opened": true`. An inference in `lens_points` with no source must start "Our read:".
- Limits, dates, and that everything fits on one page at a readable size.

It cannot tell whether a figure means what you say it means, so check label, period and entity yourself.

## Writing
- Plain, spoken English. Explain a term once if a non-specialist would stumble.
- Full figure with unit and period: "₹20,035 cr, FY26", not "strong growth". Lakh and crore for Indian companies; say the currency for others.
- `so_what` starts from the role: "Shows why...", "Use it to argue...", "Expect: ...".
- Reworded facts, no pasted sentences. Quote at most one short phrase from management.
- Mark opinion as opinion ("Our read:"). Announced is not completed; guidance is not a result.
- No filler: "leading player", "robust", "dynamic landscape", "commitment to excellence".
