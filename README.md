<div align="center">

<img src="assets/banner.png" alt="MBA Skills for Claude: case prep, company briefs, CV tailoring and exam practice" width="100%">

# MBA Skills for Claude

**Four free Claude skills for the work MBA students actually do.**

[![License: MIT](https://img.shields.io/badge/license-MIT-ffd54a)](LICENSE)
![4 skills](https://img.shields.io/badge/skills-4-2ea44f)
![Claude Code and claude.ai](https://img.shields.io/badge/works_with-Claude_Code_%7C_claude.ai-0f1a2e)
[![Stars](https://img.shields.io/github/stars/yaswanthkumarp21/mba-skills?style=flat)](https://github.com/yaswanthkumarp21/mba-skills/stargazers)

[**Install**](#install) · [case-annotate](#-case-annotate) · [company-brief](#-company-brief) · [resume-tailor](#-resume-tailor) · [exam blueprint](#-mba-ai-exam-blueprint) · [Testing](#how-they-were-tested) · [FAQ](#faq)

</div>

---

## Which one do you need?

| When you are thinking... | Use | You get |
|---|---|---|
| "I have a case to read before class." | [**case-annotate**](#-case-annotate) | The case PDF, marked up and solved |
| "I have an interview tomorrow." | [**company-brief**](#-company-brief) | A one-page brief for your role |
| "My CV has to match this job description." | [**resume-tailor**](#-resume-tailor) | A tailored CV and a list of your gaps |
| "My exam is this week." | [**mba-ai-exam-blueprint**](#-mba-ai-exam-blueprint) | Practice papers and an answer key |

## Install

In **Claude Code**, run these two commands in a terminal:

```bash
claude plugin marketplace add yaswanthkumarp21/mba-skills
claude plugin install mba-skills@mba-skills
```

Then ask in plain words. There are no commands to learn.

> Annotate this case. The course outline is attached.

<details>
<summary><b>Use it in claude.ai or the Claude desktop app</b></summary>

1. Click **Code → Download ZIP** at the top of this page and unzip it.
2. Zip the one skill folder you want, for example `skills/company-brief`.
3. Upload that ZIP under **Skills** in Claude's settings. Code execution must be turned on.

The skills were built and tested in Claude Code. They have not been tested on claude.ai, and company-brief and resume-tailor need programs that may not be there to make their PDFs.

</details>

<details>
<summary><b>Copy a single skill by hand</b></summary>

```bash
git clone https://github.com/yaswanthkumarp21/mba-skills.git
cp -r mba-skills/skills/case-annotate ~/.claude/skills/
```

Windows PowerShell:

```powershell
Copy-Item -Recurse mba-skills\skills\case-annotate "$HOME\.claude\skills\"
```

</details>

<details>
<summary><b>What your computer needs</b></summary>

Python 3.9 or newer, then:

```bash
python -m pip install -r requirements.txt
```

| Skill | Also needs |
|---|---|
| case-annotate | Tesseract, only for scanned cases |
| company-brief | Chrome, Edge or Chromium |
| resume-tailor | Microsoft Word on Windows, or LibreOffice |
| mba-ai-exam-blueprint | Word or LibreOffice, only for PDF copies |

</details>

---

## 📚 case-annotate

**Read the case the way a prepared student would.** It marks the case PDF and solves it, so you walk into class ready for a cold call.

<img src="assets/before-after.png" alt="A plain case page next to the same page with highlights, pen marks and margin notes" width="100%">

- A one-page story of the whole case, before page 1
- Highlights, circles, boxes and margin notes, each with a fixed meaning
- Questions your professor is likely to ask
- The solved case in the last pages

| Story first | Solution last |
|:---:|:---:|
| <img src="assets/case-story.png" alt="The case story page"> | <img src="assets/case-solution.png" alt="The solution page"> |

**Say:** `Annotate this case` · **See:** [sample PDF](examples/case-annotate/tidewell-annotated.pdf) · [skill folder](skills/case-annotate)

<sub>The demo case is invented, and its notes were written by hand to show the format.</sub>

## 🏢 company-brief

**Know the company in ten minutes, from the angle of your role.** Consulting, finance, marketing and strategy each get a different page.

<div align="center">
<a href="examples/company-brief/Asian-Paints-marketing.pdf"><img src="assets/company-brief.png" width="560" alt="One-page Asian Paints brief for a marketing interview"></a>
</div>

- Key numbers and recent news, with what to say about each
- Rivals, likely questions, and questions you can ask
- A separate file showing where every number came from

**Say:** `Brief me on Asian Paints for a marketing interview` · **See:** [sample PDF](examples/company-brief/Asian-Paints-marketing.pdf) · [its sources](examples/company-brief/Asian-Paints-marketing-sources.md) · [skill folder](skills/company-brief)

<sub>Sample researched on 25 Dec 2026. Figures go out of date. It is not investment advice and is not linked to the company.</sub>

## 📄 resume-tailor

**The same true work, framed for the job.** It edits your own Word CV and keeps its format.

An illustration of one bullet:

| | Bullet |
|---|---|
| Your CV | Made a weekly sales report in Excel for 14 distributors |
| For a **marketing and sales** role | Tracked channel sales across 14 distributors through a weekly Excel report |
| For an **operations** role | Set up weekly Excel reporting on 14 distributors to monitor sales flow |

- Blocks new numbers, names and tools
- Never changes employers, titles, dates or scores
- Lists what the job asks for that you do not have, and what you may be asked
- **Approved mode** for colleges that lock bullet wording: it only picks and orders

**Say:** `Tailor my CV for this job description` · [skill folder](skills/resume-tailor)

## 📝 mba-ai-exam-blueprint

**Practice papers in your course's own pattern.** It learns from your outline, past papers and slides, then writes the papers and the answers.

<img src="assets/exam-blueprint.png" alt="A practice question paper next to its answer key with a marks breakdown and model answer" width="100%">

- Five question paper sets by default, or one if the exam is tomorrow
- For every answer: how to spot the framework, a marks breakdown and scoring tips
- Guides for marketing, finance, operations, strategy, HR, analytics, law and more

**Say:** `Make practice papers from this folder` · **See:** [invented example](examples/exam-blueprint) · [skill folder](skills/mba-ai-exam-blueprint)

---

## How they were tested

Each skill was stress-tested with made-up files built to break it, and the bugs found were fixed.

| Skill | Checks that pass | Not yet tested |
|---|---|---|
| case-annotate | 38 break tests | Real published case files |
| company-brief | 37 break tests, plus 4 real companies | A number copied wrongly from its source would still pass |
| resume-tailor | 62 break tests, plus 3 job descriptions | Real student CVs, designed CVs such as Canva exports, Mac |
| mba-ai-exam-blueprint | 7 unit and 63 break tests, plus made-up student runs | The last fixes, with a live student |

**Known issue:** in case-annotate, several option labels on one line can print in reverse order.

## FAQ

<details>
<summary><b>What is a Claude skill?</b></summary>

A folder of instructions and small scripts that Claude reads when your request matches it.

</details>

<details>
<summary><b>Is it free?</b></summary>

The skills are free and MIT licensed. You need your own Claude plan.

</details>

<details>
<summary><b>Where do my files go?</b></summary>

The scripts run on your computer, or in Claude's workspace on claude.ai. The files Claude reads are sent to Claude, as with any chat. company-brief also searches the web.

</details>

<details>
<summary><b>Can I trust the output?</b></summary>

Check it. Claude can be wrong, especially on calculations. Follow your college's rules on AI use and CV approval, and do not share case PDFs or course material you have no right to share.

</details>

## Contribute

Found a bug, or want a skill for another MBA task? [Open an issue](https://github.com/yaswanthkumarp21/mba-skills/issues).

**If one of these saved you an evening, star the repo** so other students can find it.

## Credits and license

No code was copied. Ideas adapted from open-source work are listed in [CREDITS.md](CREDITS.md). [MIT](LICENSE) license; the bundled Caveat font is under the [SIL Open Font License](skills/case-annotate/assets/fonts/OFL.txt). Not linked to any university or company named here.
