# Tests

`python -m bench tests` prints this list from the code. Run a subset with `--tests S1,F4`.

| Test | What happens | What it shows |
| --- | --- | --- |
| **Startup** | | |
| S1 | First launch with an empty profile | Window shown, first paint, ready, CPU, memory |
| S2 | Relaunch after the first-run pages were completed once | The same, as on the second day |
| S3 | Sit idle with an empty editor, connected | Baseline memory, per process |
| S4 | Sit idle for 20 seconds | Background CPU use |
| **Query, default settings** | | |
| Q1 to Q5 | `SELECT *` from 100, 5,000, 100,000, 1,000,000 and 5,000,000 rows | What a new user sees, including the tool's own row limit |
| **Query, every row fetched** | | |
| F1 to F5 | The same five with the row limit off | Cost of really loading the result |
| **Result shapes** | | |
| R1 | 200 columns by 5,000 rows | Wide results |
| R2 | 200 rows with a 100 KB JSON document each | Large cells |
| R3 | Join and aggregate over 1,000,000 rows | Server time dominates; a check that tools agree when they should |
| R4 | `SELECT 1` ten times, median | Fixed overhead per query |
| R5 | A syntax error | Time until the message is visible |
| R6 | Cancel a 60 second query (PostgreSQL only) | Time until the tool is usable again |
| **Grid** | | |
| G1 | Scroll 100,000 rows with the mouse wheel (Page Down in terminals) | Frame times |
| G2 | Jump to the last of 100,000 rows | Response to one key |
| G3 | Select all and copy 5,000 rows | Time until the clipboard holds them all |
| **Editor** | | |
| E1 | Type in an empty editor | Key latency baseline |
| E2 | Paste a 1 MB script | Parsing and highlighting |
| E3 | Type at the top of that script | Key latency under load |
| E4 | Page down through it | Frame times |
| E5 | Jump to its end | Response to one key |
| E6 | Paste a 5 MB script | The same as E2, harder |
| E7 | Select all and delete it | Editing cost |
| **Memory over time** | | |
| M1 | Hold a 1,000,000 row result | Memory per result, and bytes written to disk |
| M2 | Replace it with one row and wait 15 seconds | Whether memory comes back |
| M3 | Run a 5,000 row query ten times | Growth |

## Where the list came from

We listed what SQLly offers and kept what nearly every SQL client also has, because a test only one tool can take is an advert. Running queries, large results, scrolling, copying, cancelling, error display and large scripts became tests. These were left out because tools differ too much for one fair action: schema compare, data compare, import and export wizards, ER diagrams, query plans, debugging, completion popups, dashboards and AI features. Suggestions for a fair way to test any of them are welcome, above all from people who make other tools.

Some tests do not favour SQLly. G2 is n/a for it on Linux, because its grid has no key for the last row.
