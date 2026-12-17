# Adding a tool

Two files describe a tool. `tools/catalog.yaml` says what it is and how to install it. `tools/recipes/<id>.yaml` says how to drive it: which keys run a query, where the editor is, how to turn the row limit off.

## Work loop

```bash
scripts/run.sh shell                       # or any machine with the runner container up
scripts/pose.sh pose dbeaver               # open the tool in a clean profile and leave it open
scripts/pose.sh pose dbeaver --raw         # the same, but stop before the recipe's `open` steps
echo "click 900 400" | scripts/pose.sh do  # run steps against it; prints timings and saves shot.png / shot.jpg
```

Steps on stdin for `do` are the recipe steps below plus `sql <text>` (replace the editor text) and `run` (run the query and print the measurements). `POSE_DIR` is where the screenshots go and `POSE_CONTAINER` picks the container. `shot.jpg` is 1280x720, so multiply its coordinates by 1.5.

Then run the tests whose actions can silently do the wrong thing, and look at every screenshot they save:

```bash
python -m bench run --tools <id> --reps 1 --out check --debug --tests S1,Q2,Q4,R5,R6,E2,E3,E4,E5,E7,F3,F4,G1,G2,G3
```

Only when each screenshot shows what the test claims, add `verified: <version> on <date>` under the platform. A run uses verified recipes only unless asked for more.

## Recipe keys

| Key | Meaning |
| --- | --- |
| `launch` | Command and arguments. `*` in an absolute path is expanded. Web tools use `server` and `url` instead; terminal tools are wrapped in the standard terminal. |
| `seed` | Files written into the empty profile before launch: `path` (relative to the profile) and `text`. |
| `seed_command` | One command run after the files are written. A failure is only noticed when the command exits with an error, so check what it did. |
| `keep` | Profile paths that survive a reset, such as downloaded JDBC drivers. |
| `env`, `vars` | Extra environment variables and template variables. |
| `engines` | Template variables per database engine. An engine that is missing here is not supported by the recipe. |
| `open` | Steps from a fresh window to a connected, empty, focused editor. |
| `focus_editor`, `clear_editor`, `after_paste` | Steps around replacing the editor text. The defaults are none, `mod+a` then `delete`, and none. `after_paste` must close any completion popup. |
| `paste` | The paste key. Default `mod+v`. |
| `run` | Steps that run the query. |
| `cancel` | Steps that cancel a running query. |
| `focus_results` | Steps that focus the grid. The first `click X Y` is also where the wheel scrolls. |
| `grid_scroll_key` | Terminal tools only: scroll with this key instead of the wheel. |
| `last_row`, `copy_all` | Jump to the last row; select all and copy. Leave out if the tool has no such key. |
| `doc_start`, `doc_end` | Default `mod+home` and `mod+end`. |
| `whole_page` | Web tools whose result is a new page: a JavaScript test for something at its very end, such as `document.querySelector("textarea")`. A page cut off halfway fails. |
| `ignore` | Screen areas, `X Y WIDTH HEIGHT`, whose changes are not timed. Only for notifications that disappear by themselves and for progress bars that keep moving after the result is complete, never for anything that shows the result. Say in a comment what is there. |
| `unavailable` | Tests this tool cannot take, with the reason: `{E2: "its editor refuses a pasted script"}`. Shown as n/a. Use it for things the tool cannot do, never for a slow or bad result. |
| `full` | How to turn the row limit off: any of the keys above to override, `seed` files to add, `same_as_default: true` if there is no limit, or `unsupported: <reason>`. A tool with a fixed limit adds `up_to: <rows>`, and then still takes the tests that stay below it. |
| `platforms` | One entry per OS this recipe works on, with overrides and `verified`. |

Template variables: `{{app}}` (install folder), `{{home}}` (profile), `{{host}}`, `{{port}}`, `{{user}}`, `{{password}}`, `{{database}}`, `{{engine}}`, `{{cdp}}`, `{{python}}`.

## Steps

`key ctrl+enter` (`mod` is Cmd on macOS, Ctrl elsewhere), `type <text>`, `paste <text>`, `click X Y`, `dclick X Y`, `rclick X Y`, `wheel X Y NOTCHES`, `wait SECONDS`, `settle SECONDS` (until the screen is still that long), `window TITLE` (wait for it), `ifwindow TITLE | step | step`, `arrange` (resize the main window to 1920x1080), `js <code>` (Chromium tools started with a debugging port; setup only, never in a timed step), `park`.

## Fairness rules

- Always connect through `{{host}}:{{port}}`. That is the measuring proxy; a direct connection produces no timings.
- Use the tool's defaults. Seed only what is needed to connect, skip first-run dialogs and turn off things that would interrupt the run (tips, update prompts). Never tune a tool for speed or slow it down: no heap changes, no disabled highlighting, no hidden panels.
- Turn update prompts off in the tool's own settings, even if none appears today. Versions are pinned, so each tool will sooner or later announce a newer one in the middle of a run.
- If the tool needs a licence or an account to start, or its terms forbid automated use, leave it out and say why in the catalog's `skip`. Never work around a licence check.
- If a tool has no key for something, leave the key out. "Not available" is a fair result; a made-up action is not.
