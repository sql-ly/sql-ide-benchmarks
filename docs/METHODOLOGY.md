# Methodology

## How a number is made

1. The tool starts with an empty profile, in a window of exactly 1920x1080.
2. It connects to the database through a small TCP proxy that records when bytes pass and how many, per connection, so a dashboard that polls the server on another connection does not count as part of the query.
3. The benchmark sends real mouse and keyboard input: XTEST on Linux, SendInput on Windows, CGEvent on macOS.
4. A separate thread captures the screen as fast as the platform allows and records which 40x40 pixel tiles changed, and when.
5. Another thread samples CPU time and memory of the whole process tree four times a second.

The clock starts just before the key press. Shortcuts are held for 40 ms, as a person would, because some tools miss shorter ones. The press itself is sent at once. Only G3 sends two shortcuts in its timed part, so its figure includes one such hold for every tool with a two-shortcut recipe. Nothing is read from a tool's own "query took 12 ms" label, because tools define that differently.

## Measurements

| Measurement | Meaning |
| --- | --- |
| First paint | First changed pixels after the action. This may only be a spinner. |
| First rows | First change covering at least 1% of the window after the server's first byte. This is an approximation of "rows are visible". |
| Final result | The later of the last such change and the last byte from the server, up to the first moment pixels, packets and CPU have all stood still. We watch three seconds more: if the tool uses over half a CPU-second more than it does at rest in that time, it was not finished, and the wait goes on. A notification that fades away does not count. |
| Busy until | When the process tree last used clearly more CPU than it does at rest, to the nearest quarter second. Read it next to the final result: if it is much later, the visible part was finished but the tool was not, for example a web page still loading rows further down. For web tools the browser must also say the page is complete, and when the action loads a new page the final result is never earlier than the end of that load. If a tool is still busy 180 seconds after the screen stops changing we stop waiting, and `still_busy` is set in the raw data. |
| Quiet | The same, but counting any changed pixel. It is in the raw data and not in the report, because a fading scrollbar is not a result arriving. |
| Frame times | Time between distinct screen updates while scrolling steadily. The lag after release is how long the view keeps moving once input stops. |
| Key latency | Key press to changed pixels, one key at a time. |
| CPU | CPU-seconds used by the process tree, and percent of one core. |
| Memory | PSS on Linux, private bytes on Windows, USS on macOS. These are not the same thing, so **never compare memory between operating systems**. Includes the browser of a web tool and the terminal of a terminal tool. |
| Written to disk | Bytes written during the test. A tool that moves results to a file uses less memory; this shows where they went. Not available on macOS. |

The report gives the median of the valid runs with the minimum and maximum beside it. The default is five repetitions, with the order of the tools shuffled each time.

## Keeping it fair

- **Default settings and "every row" are separate tests.** Many tools fetch only the first few hundred rows. That is a reasonable design, but timing it against a tool that fetches a million would be nonsense. The Q tests use defaults and report how many rows were fetched. The F tests switch the limit off in every tool that allows it.
- **A partial result does not count.** An F test is thrown out when the server sent fewer rows than the table holds. On PostgreSQL the server's own counter decides; on other engines the size of the traffic does, which is weaker.
- **The rows must be on screen.** A tool can receive every row and then show an out-of-memory error. The screenshot is read with OCR, and the run is thrown out if it shows such an error or no rows.
- **The view must move.** A scroll or jump that changes nothing fails instead of scoring zero.
- **A claim is checked.** Typed and pasted text must be readable on screen. A cancelled query must be gone from the server, or the tool must have dropped the connection; a message saying "cancelled" is not enough.
- **Fetched is not kept.** Some tools download every row and then show the first few thousand. "Rows fetched" counts what the server sent, and the notes in TOOLS.md say what is shown.
- **No tuning.** Recipes set what is needed to connect and dismiss first-run dialogs. No heap sizes, no disabled highlighting, no closed panels, for any tool.
- **Missing is not slow.** If a tool has no key for something, the report says n/a.
- **Failures are shown.** Crashes, time-outs and thrown-out runs stay in `raw.jsonl` and are listed under the table.

## Trials and licences

TableThing (7 days) and DbSchema (15 days of Pro) start a trial on first launch. Their recipes keep the licence state between tests, so a run never renews a trial. A new container or a teardown does start from zero, so finish a comparison within one trial and do not use teardown to get another. Say in a published result which edition was running.

Some tools may not be redistributed. The runner image contains none of them: they are downloaded from their publishers into a Docker volume. Do not publish that volume.

## Data

Rows come from a fixed integer generator, so everybody loads the same bytes; a unit test and `locks/data.json` hold the checksums. There are 13 columns of mixed types. The row sets hold 100, 5,000, 100,000, 1,000,000 and 5,000,000 rows, and the smaller ones are the first rows of the larger ones. `wide_5k` has 200 columns and `big_cells` holds 100 KB JSON documents. Only one database server runs at a time.

## Limits

- **Precision is bounded by screen capture.** Each report states its own interval. Differences smaller than that mean nothing, and frame times cannot show a rate above it.
- **Capture and OCR share the machine with the tool.** The cost is the same for every tool but not zero.
- **The container renders in software.** GPU-drawn tools (GPUI, some Electron and Tauri apps) lose the hardware they were designed for, and others do not. Container runs are for checking the harness and the recipes, not for comparing tools.
- **The pixels are timed at the compositor,** not at the monitor or the keyboard. Real input latency is higher for every tool.
- **One vendor's recipes.** We know our own tool better than the others. A recipe marked verified means its screenshots were checked, not that the vendor agreed to it.
- **The databases are local,** so network latency, which hides many of these differences in daily use, is close to zero.
- **Versions move.** A result is about the version printed beside it.

## Publishing results

Use real hardware and at least five repetitions. Publish the whole results folder, not only the report, and keep the caveats at the top. Say which machine it was. Do not merge numbers from different machines or operating systems into one table. Results we publish go in `results/published/`.
