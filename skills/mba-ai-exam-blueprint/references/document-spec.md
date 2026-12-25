# The JSON that make_documents.py reads

Save as UTF-8. Several files are merged in order: the first carries `course` and front matter, and each may add `sets` and `guide` blocks. Keys such as `course` or `total_marks` must not differ between files.

```json
{
  "taught_from": ["Unit 2 slides"],
  "course": "Marketing Management",
  "details": ["End-term practice", "Time: 2 hours"],
  "instructions": ["All questions are compulsory."],
  "total_marks": 10,
  "objective_marks": {"CLO2": 10},
  "guide": [
    {"heading": "How to use this key"},
    {"table": [["Question wording", "Framework"], ["\"who should we target\"", "STP"]]}
  ],
  "sets": [
    {
      "name": "Set A",
      "coverage": "CLO2",
      "context": ["Case or exhibit shared by the set."],
      "sections": [
        {
          "heading": "Section A",
          "questions": [
            {
              "text": "Recommend a target segment for the brand.",
              "context": ["Optional case extract or data."],
              "marks": 10,
              "difficulty": "medium",
              "objective": "CLO2",
              "topic": "Targeting",
              "source": "Exam case, p.4; session 3 slides",
              "framework_spotter": "\"Which segment\" means STP, not the 4Ps.",
              "marks_breakdown": [["Segmentation table", 4], ["Choice with evidence", 4], ["Risk", 2]],
              "answer": [{"heading": "Position"}, "Target **working parents**."],
              "tips": ["Name the segment you reject and why."]
            }
          ]
        }
      ]
    }
  ]
}
```

## Fields
| Field | Needed | Meaning |
|---|---|---|
| `course` | yes | Heading and file names |
| `details`, `instructions` | no | Front of the paper (instructions repeat on each set). The script adds the maximum marks and, from `duration_minutes`, the time |
| `assumptions` | when anything is assumed | List of text, printed on both files |
| `taught_from` | yes | Slides, notes, cases and faculty answers the answers rest on, or `[]`. Empty adds a general-knowledge note to the key. Not printed otherwise |
| `past_questions` | when a paper was supplied | Its question texts; new questions that are too close are rejected. Not printed |
| `difficulty_mix` | yes, in practice | e.g. `{"easy": 30, "medium": 50, "hard": 20}`; all sets together must be within 10 points, or as close as the question marks allow. The real mix is printed |
| `total_marks` | yes | Every set must add up to this |
| `duration_minutes` | when known | Each set's model answers must be writable in this time (22 words a minute at most) and long enough to earn their marks |
| `objective_marks` | when the outline gives them | Marks per objective. Each set must match; a set with "any N of M" must at least cover every objective. Without it, all sets must cover the same objectives |
| `guide` | no | Blocks printed before the answers |
| `sets[].name` | yes | Unique |
| `sets[].coverage` | no | Line under the set heading |
| `sections[].heading`, `note` | no | Section title and rule |
| `sets[].context`, `sections[].context` | no | Case or data shared by several questions, printed once above them |
| `sections[].attempt` | for "any N of M" | Its questions must carry equal marks |
| question `text`, `marks`, `difficulty`, `objective`, `topic`, `source` | yes | `difficulty`: easy, medium or hard |
| question `framework_spotter`, `marks_breakdown`, `answer`, `tips` | yes | Breakdown marks must total the question's marks |
| `context`, `options` | no | Printed on the paper under the question |
| `alternative` | no | The OR question: `text`, `answer`, `framework_spotter`, `marks_breakdown`, `tips`, `difficulty`, `objective` (same as the question's), `topic`, `source` |
| `answer_option` | for 1 or 2 mark questions with `options` | Number of the correct option, 1 for the first; printed in the key |
| `numerical` | when true | A calculation question; fewer words are needed |
| `general_knowledge` | when true | Adds a note under the answer (once at the front if every answer has it) |

For a 1 or 2 mark question with `options`, the spotter, breakdown and tips may be left out.

## Blocks
Used in `guide`, `context` and `answer`: a string (paragraph), or an object with one key: `heading`, `bullets`, `numbered` or `table` (rows, first row is the header). `**words**` prints bold, `*word*` italic, and lines typed as `### heading`, `- item` or `1. item` are laid out. Use the block objects for tables.

Any field not listed here is rejected, so a misspelling cannot silently drop content.
