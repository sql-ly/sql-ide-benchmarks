"""What every number means and how it feels to the person using the tool. Reports and docs/READING_RESULTS.md are both built from this."""

# The usual limits from usability research: 0.1 s feels instant, 1 s keeps your train of thought, 10 s keeps your attention.
WAITS = [(100, "instant"), (300, "quick, with a slight pause"), (1000, "a noticeable wait"), (10_000, "a real wait; you watch it load"),
         (float("inf"), "you go and do something else")]
KEYS = [(50, "letters appear as you press"), (100, "very slightly soft"), (200, "visibly behind your fingers"),
        (float("inf"), "you type ahead of the screen")]
# A wheel step is sent every 40 ms or so. A tool that redraws once per step therefore scores about 40 and has kept up perfectly.
FRAMES = [(55, "keeps up with the wheel"), (100, "slightly choppy"), (250, "choppy"), (float("inf"), "jumps from place to place")]
IDLE = [(2, "asleep when you are"), (10, "a little background work"), (float("inf"), "always working; drains a laptop battery")]

STATS = {
    "window_ms": ("Time until the tool's window exists.", "Until then you wonder whether you really clicked the icon."),
    "first_paint_ms": ("Time until anything changes on screen: at startup the first thing drawn, otherwise any reaction, such as a pressed button or a "
                       "spinner. It is **not** the first row of data.",
                       "The \"did it hear me?\" moment. Under 100 ms the tool seems to react to your finger. Slower than that and people click twice."),
    "final_ms": ("Time until the last real change on screen and the last byte from the server. At startup this is a ready window.",
                 "How long you wait for the answer. Under 100 ms feels instant, under 1 second keeps your train of thought, and after 10 seconds you "
                 "have switched to something else."),
    "busy_ms": ("When the tool's processor use last stood above its resting level, to the nearest quarter second. A dash means it never did.",
                "If this is far above the final result, the screen looks finished but clicks and typing may still be sluggish until this moment."),
    "cpu_s": ("Processor time spent. 1 second is one processor core fully used for one second, and several cores add up.",
              "You do not see it, you hear and hold it: fans, heat, battery, and other programs slowing down."),
    "cpu_pct": ("Average processor use while nobody touches the tool. 100 is one full core.",
                "Close to 0 means you can leave it open all day. Above roughly 10, a laptop battery notices."),
    "mem_peak_mb": ("The most memory the tool held during the test, all its processes together.",
                    "Nothing, until the machine runs out. Then everything you have open gets slow, not only this tool."),
    "mem_end_mb": ("Memory held at the end.", "What it costs to leave the tool open in the background."),
    "mem_before_mb": ("Memory before the test started.", "The starting point for the figures beside it."),
    "mem_held_mb": ("Memory while the big result is open.", "The price of leaving that result tab open. A few such tabs can fill a 16 GB laptop."),
    "mem_after_mb": ("Memory after the work is done.", "If it stays far above \"before\", the tool keeps what it no longer needs, and only a restart gets it back."),
    "mem_growth_mb": ("Memory gained by repeating the same query.", "Near zero is healthy. Steady growth is why a tool feels slow at the end of the day and fine after a restart."),
    "disk_mb": ("Data written to disk during the test.", "Some tools park large results on disk instead of in memory. That saves memory and costs disk wear, and it is slower on an old disk."),
    "rows_served": ("Rows the server handed over, where it can be counted.",
                    "Read this before comparing times. A tool that fetched 200 of 5,000 rows had far less to do, and you will wait again when you scroll."),
    "frame_p50_ms": ("The typical gap between two screen updates while scrolling. Half were shorter.",
                     "Wheel steps arrive about every 40 ms, so 40 means one redraw per step and is keeping up. Lower means the tool also draws in between, "
                     "which looks smoother but shows the rows no sooner."),
    "frame_p95_ms": ("Only 1 gap in 20 was longer than this.", "How rough the rough moments are. Above 100 ms you see stutter, and reading while you scroll stops working."),
    "frame_max_ms": ("The longest single gap.", "The worst hitch. Above about 500 ms it looks as if the tool froze."),
    "lag_after_release_ms": ("How long the view kept moving after the last wheel step or key press.",
                             "You stop, it does not. Short can be a deliberate glide. Long means it is catching up, and you overshoot the row you wanted."),
    "key_p50_ms": ("Typical time from key press to the letter on screen.", "Under 50 ms typing feels direct."),
    "key_p95_ms": ("Only 1 key in 20 was slower than this.", "The occasional sticky key. Above 100 ms you notice it; above 200 ms you type ahead and correct mistakes blind."),
    "key_max_ms": ("The slowest key.", "One hiccup in 40 keys. It matters only if it is large."),
}

TESTS = {
    "S1": "You have just installed the tool and open it for the first time.",
    "S2": "You open it on an ordinary morning, with your connection already set up.",
    "S3": "It sits connected in the background while you work elsewhere.",
    "S4": "It sits open and untouched while you read something else.",
    "Q1": "A quick look at a small table, the thing you do all day.",
    "Q2": "Opening a small table without changing any settings. Some tools fetch only the first page.",
    "Q3": "Opening a mid-sized table without changing any settings.",
    "Q4": "Forgetting the WHERE on a big table. A row limit protects you here.",
    "Q5": "Forgetting the WHERE on a huge table. Without a limit this is the moment a tool hangs.",
    "F1": "The small table again, with every row really loaded.",
    "F2": "5,000 rows, all of them in the grid.",
    "F3": "You need the whole result, 100,000 rows, to scroll through or copy.",
    "F4": "Pulling a full million rows into the tool. Some do it, some stall, some run out of memory.",
    "F5": "Five million rows: more than anyone reads, and a test of whether the tool survives.",
    "R1": "A very wide table, as in a data warehouse: 200 columns.",
    "R2": "Rows that each hold a big JSON document.",
    "R3": "A heavy report query. The server does the work, so the tools should come out close together.",
    "R4": "The tool's own overhead on every single query you run, with nothing else in the way.",
    "R5": "You made a typo. How soon do you know?",
    "R6": "You started the wrong query and hit Stop. How soon can you work again?",
    "G1": "Spinning the mouse wheel through a long result, looking for a row.",
    "G2": "Pressing the key for the last row of a long result.",
    "G3": "Select all, copy, and paste into Excel. This is the time from the copy command until all rows can be pasted.",
    "E1": "Typing a query in an empty editor.",
    "E2": "Pasting a big script, such as a schema dump, and waiting for the editor to calm down.",
    "E3": "Fixing a line at the top of that big script.",
    "E4": "Paging through that script to find something.",
    "E5": "Jumping to the end of that script.",
    "E6": "The same paste with a script five times the size.",
    "E7": "Deleting that script to start over.",
    "M1": "Keeping a million-row result open while you carry on.",
    "M2": "Whether the tool gives the memory back once that result is gone.",
    "M3": "Running the same query over and over, as you do when tuning it.",
}


def band(table, v):
    return next(word for limit, word in table if v <= limit)


def feel(test, get):
    """Plain words for one result, from the same limits for every tool. `get` returns a median or None."""
    if test in ("G1", "E4"):
        v, worst, lag = get("frame_p95_ms"), get("frame_max_ms") or 0, get("lag_after_release_ms") or 0
        if v is None:
            return "-"
        out = band(FRAMES, v)
        if worst >= 500:
            out += f", but froze once for {worst / 1000:.1f} s"
        elif lag >= 300:
            out += f"; moves on for {lag / 1000:.1f} s after you stop"
        return out
    if test in ("E1", "E3"):
        return "-" if get("key_p95_ms") is None else band(KEYS, get("key_p95_ms"))
    if test == "S4":
        return "-" if get("cpu_pct") is None else band(IDLE, get("cpu_pct"))
    if test in ("S3", "M1", "M2", "M3"):
        return None
    return "-" if get("final_ms") is None else band(WAITS, get("final_ms"))


def stat_table(fields, label):
    return ["| Column | What it is | How you feel it |", "| --- | --- | --- |"] + [f"| **{label(f)}** | {STATS[f][0]} | {STATS[f][1]} |" for f in fields]


def feel_table():
    def row(name, table, unit):
        return f"| {name} | " + " · ".join(f"{'over ' + format(table[i - 1][0], ',') if lim == float('inf') else 'up to ' + format(lim, ',')} {unit}: {w}"
                                           for i, (lim, w) in enumerate(table)) + " |"
    return ["| For | Words used |", "| --- | --- |", row("Waiting", WAITS, "ms"), row("Typing", KEYS, "ms"),
            row("Scrolling", FRAMES, "ms"), row("Idle processor use", IDLE, "%")]
