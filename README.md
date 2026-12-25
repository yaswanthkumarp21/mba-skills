<div align="center">

<img src="assets/banner.png" alt="MBA Skills for Claude: case prep, company briefs, CV tailoring and exam practice" width="100%">

# MBA Skills for Claude

**Free Claude skills for MBA students. Each one is separate: take only the one you need.**

[![License: MIT](https://img.shields.io/badge/license-MIT-ffd54a)](LICENSE)
![4 standalone skills](https://img.shields.io/badge/standalone_skills-4-2ea44f)
[![Stars](https://img.shields.io/github/stars/yaswanthkumarp21/mba-skills?style=flat)](https://github.com/yaswanthkumarp21/mba-skills/stargazers)

</div>

## Pick a skill

Every skill has its own repository, with its own install steps and examples. None of them needs the others.

<table>
<tr>
<td width="50%" valign="top">

<a href="https://github.com/yaswanthkumarp21/case-annotate"><img src="https://raw.githubusercontent.com/yaswanthkumarp21/case-annotate/main/assets/banner.png" alt="case-annotate"></a>

### 📚 [case-annotate](https://github.com/yaswanthkumarp21/case-annotate)

Turn a case PDF into a marked-up, solved copy you can take to class.

**Say:** `Annotate this case`

**[Get this skill →](https://github.com/yaswanthkumarp21/case-annotate#install)**

</td>
<td width="50%" valign="top">

<a href="https://github.com/yaswanthkumarp21/company-brief"><img src="https://raw.githubusercontent.com/yaswanthkumarp21/company-brief/main/assets/banner.png" alt="company-brief"></a>

### 🏢 [company-brief](https://github.com/yaswanthkumarp21/company-brief)

A one-page company brief for your interview, written from the angle of your role.

**Say:** `Brief me on Asian Paints for a marketing interview`

**[Get this skill →](https://github.com/yaswanthkumarp21/company-brief#install)**

</td>
</tr>
<tr>
<td width="50%" valign="top">

<a href="https://github.com/yaswanthkumarp21/resume-tailor"><img src="https://raw.githubusercontent.com/yaswanthkumarp21/resume-tailor/main/assets/banner.png" alt="resume-tailor"></a>

### 📄 [resume-tailor](https://github.com/yaswanthkumarp21/resume-tailor)

Tailor your CV to a job description without adding a single invented fact.

**Say:** `Tailor my CV for this job description`

**[Get this skill →](https://github.com/yaswanthkumarp21/resume-tailor#install)**

</td>
<td width="50%" valign="top">

<a href="https://github.com/yaswanthkumarp21/mba-ai-exam-blueprint"><img src="https://raw.githubusercontent.com/yaswanthkumarp21/mba-ai-exam-blueprint/main/assets/banner.png" alt="mba-ai-exam-blueprint"></a>

### 📝 [mba-ai-exam-blueprint](https://github.com/yaswanthkumarp21/mba-ai-exam-blueprint)

Practice papers and an answer key in your course's own exam pattern.

**Say:** `Make practice papers from this folder`

**[Get this skill →](https://github.com/yaswanthkumarp21/mba-ai-exam-blueprint#install)**

</td>
</tr>
</table>

## Install one skill

Open the skill's repository and follow its **Install** section. For example, only case annotation:

```bash
git clone https://github.com/yaswanthkumarp21/case-annotate.git ~/.claude/skills/case-annotate
```

<details>
<summary><b>Prefer one plugin marketplace?</b></summary>

Add it once, then install only the skills you want.

```bash
claude plugin marketplace add yaswanthkumarp21/mba-skills
claude plugin install case-annotate@mba-skills
```

Change `case-annotate` to `company-brief`, `resume-tailor` or `mba-ai-exam-blueprint`.

</details>

## About this repository

This is the front page. The [skills](skills) folder links to each skill's own repository, so there is no second copy of the code here.

[MIT](LICENSE) license. Not linked to any university or company named in these skills.
