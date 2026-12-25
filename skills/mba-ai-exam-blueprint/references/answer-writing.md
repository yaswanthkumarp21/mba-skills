# Writing the answer key

The reader has limited exam time and wants to score. Write what a strong student could reproduce, not a textbook chapter.

## Front matter (`guide` in the spec)
Include the parts that help for this course:
1. How to use this key, and the pattern it follows.
2. For case-based exams, a case fact bank and numbers cheat sheet: figures worth remembering, plus derived numbers (margins, growth, per-unit contribution) with the formula. Mark derived figures as derived.
3. Framework spotter: a table of question wording, framework to use, what to pull from the case.
4. A universal answer structure for this paper's usual mark value.

## Each question
Write a sample answer to that exact question, at the depth its marks ask for and in the style the faculty's material shows.

- **framework_spotter**: the words in the question that point to the framework, and the tempting wrong one. One or two sentences.
- **marks_breakdown**: components and marks, adding up to the question's marks. For example: framework 2, application with case evidence 5, counterpoint 1, recommendation 2.
- **answer**: follows the breakdown in the same order, so the student sees where each mark is earned.
- **tips**: two to four very short points that move an average answer to a top one.

## Length by marks
Work out the time budget first, because it wins over the table:

words per mark = (exam minutes x 0.85) x 20 / total marks

The 0.85 leaves time to read and plan, and a student writes about 18 to 22 words a minute. Each answer is about its marks times that figure. For 60 marks in 2 hours that is 34 words a mark, so a 10-mark answer is about 340 words, not 600.

Use the table for shape, and as the most worth writing when time is generous.

| Marks | Most words | Shape |
|---|---|---|
| 1 to 3 | 20 to 90 | Point and example |
| 4 to 7 | 150 to 300 | Concept, application, one-line judgement |
| 8 to 10 | 450 to 650 | Opening position, framework, application with evidence, counterpoint, recommendation |
| 11 to 14 | 550 to 800 | Position, framework, application, options, recommendation |
| 15 to 20 | 700 to 1100 | Issue, framework, analysis, options, decision, plan, risks |

Above 20 marks, split the answer under headings and use the time budget.

The target is the time budget, or the top of the band if that is less. Plan each answer before writing it: give each line of the marks breakdown its share of the target (target x line marks / question marks), write the parts to those lengths in order, and end on the conclusion. Never add paragraphs after it. The script rejects an answer under 85% of the target (40% for questions marked `numerical`; 1 and 2 mark multiple-choice questions are exempt).

A multiple-choice question of 1 or 2 marks needs `answer_option` (the correct option's number) and an answer giving the reason, without repeating the letter. Vary which letter is correct; `framework_spotter`, `marks_breakdown` and `tips` can be left out.

## Quality rules
- Answer the question in the first sentence.
- Draw frameworks as tables where possible.
- Every framework dimension carries a case fact, number or named example. Do not invent case facts.
- Recommendations are specific, time-bound and name the trade-off.
- Numericals: formula, substitution, result with unit, what it means. Compute with code.
- Follow the faculty's definitions and notation. Where they conflict with standard theory, follow the course, and flag it in your reply.
- Where the material lacks what an answer needs, set `general_knowledge` to true.
