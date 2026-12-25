---
name: case-annotate
description: Annotate and solve a business case study PDF the way an MBA student would before class - colour highlights, pen marks (circles, underlines, boxes, numbering, stars), margin notes, expected faculty questions, and a solved case in handwritten pages, all on the same case PDF. Use whenever the user says "annotate", "annotate the case", "mark up this case", "solve this case", "case prep", "prepare this case for class", or shares or names a case file (Harvard/HBS, Ivey, Darden, IIM, INSEAD, codes like 9-396-156, W21064, IMB799, PDF-ENG), even if they do not say "skill" and even if only the file name is given. Not when they only want a summary, and not for editing non-case PDFs.
---

# Case annotate

Output: the **case PDF itself** with the notes on it (saved as `CASE_annotated.pdf`; the original is left untouched), with a **case story** page before page 1, a note margin, key players squared, pen marks, and the case **solved** in pages at the end. The student takes it to class.

Needs Python 3 with PyMuPDF (`python -m pip install pymupdf`). Scanned cases also need Tesseract. `${CLAUDE_SKILL_DIR}` below is this folder.

## 1. Inputs

Find the case PDF and the course outline (or subject). The outline matters because it lists the frameworks the student has actually been taught.

If no outline is attached, mentioned or findable, ask for it once, saying it is recommended: with it the case is solved using the course's own frameworks; without it the case is still solved, but in plain language with no frameworks named. If they have none, or nobody can answer, continue in that plain (`implicit`) mode. Do not guess a syllabus.

Ask anything else in the same message only if you cannot tell it from the conversation, memory or outline, such as a choice a simulation case asks the student to mark, or parts B/C not shared. Solving the case is not a question; it is always done unless they say they want marks only. Colours and shapes are settled.

Read readings named in the outline that were not provided by searching the web. Frameworks come from sessions up to this case's session.

## 2. Extract

```bash
python "${CLAUDE_SKILL_DIR}/scripts/extract.py" "CASE.pdf" --out WORK
```

`WORK` is a scratch folder. Read all of `WORK/units.txt`, and look at the page images for exhibits and blank space. Scans are read with Tesseract, or on Windows with the built-in text recognition; check figures and table cells against the page images, and tell the user the file was a scan. Exit code 3 means a page could not be read: say so, and do not guess its content. `units.txt` ends with the highlights and comments already on the PDF: keep them, and answer the student's questions.

## 3. Solve the case first

Read [references/case-method.md](references/case-method.md) and follow it: set the framework mode, size up, name the case type, work the numbers, reach a recommendation. For each concept the outline only names, search the web and read what is reachable; say which readings you could not open, and tag recalled facts "(verify)". Keep the student's name, email and course watermark out of searches.

## 4. Write notes.json

Read [references/note-craft.md](references/note-craft.md) (what to mark with which shape, how to write) and [references/notes-format.md](references/notes-format.md) (the file). Write `WORK/notes.json` in one pass after solving, so every mark points towards the answer and numbered marks match the solution.

## 5. Render and fix

```bash
python "${CLAUDE_SKILL_DIR}/scripts/render.py" --work WORK --notes WORK/notes.json --out "CASE_annotated.pdf" --dry-run
```

Fix every `PROBLEM:` line (a phrase not found means copy it again from `units.txt`; notes that do not fit must be shortened or cut), then run without `--dry-run`. No PDF is written while a problem remains.

## 6. Look at every page

Open each image in `WORK/preview` and run the self-review at the end of note-craft.md. The script catches missing phrases and overflow; only looking catches a note beside the wrong line or a box over text. Fix and re-render until clean.

## 7. Deliver

Send the annotated PDF (save it beside the case or in the working folder). In a few lines, give: the answer to the case in one or two sentences, page count, session and frameworks used (or that none were named), and what was not verified or should be checked against their slides.

## Method sources

The workflow borrows ideas, not code, from open-source skills: numbered text units mapped to stored geometry and a dry-run check (cizzoo/pdf-highlighter-skill, kadenoc/pdf-highlight; neither has a license), highlight budgets and the removal/duplication tests (kadenoc), and read-fully-first then locate (dengls24/annota, MIT).
