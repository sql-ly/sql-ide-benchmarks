# Results

Each run writes one folder here. Runs are ignored by Git; results that were reviewed for publishing go in `published/`.

| File | Content |
| --- | --- |
| `report.md` | Tables with medians and ranges |
| `summary.csv` | The same figures, plus every other measurement, for a spreadsheet |
| `raw.jsonl` | One line per tool, test and repetition, including failures |
| `environment.json` | Machine, operating system, how memory was counted, caveats |
| `screens/` | What was on screen after the first repetition, and after every failure |

`python -m bench report <folder>` rebuilds the report from `raw.jsonl`.

Nothing has been published yet.
