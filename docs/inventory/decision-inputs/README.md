# Decision inputs

Inventory of every pipeline decision made by regex, free-text comparison or event order. One fragment per concern in this folder. The format test is `agent-pipeline/tools/tests/test_decision_inventory.py`; it reads every Markdown fragment here except `README.md` and `gaps.md`.

## Fragment names

`runtime-<concern>.md` for decisions that change a result at run time, `lint-<concern>.md` for plan lint. Any other name fails the test.

Each fragment holds one table, then ends with `Scanned:` lines naming the files read.

## Table

Header, exact:

| path:line | symbol | kind | decides | field | phase | status |
|---|---|---|---|---|---|---|

- `path:line`: repo-relative path, a colon, then the line number. The format test checks the path; the line number is checked by the cite rule below.
- `symbol`: the def, class or assigned name that holds the decision. A class member is `Class.member`.
- `kind`: `regex`, `string` or `order`.
- `decides`: what the decision chooses.
- `field`: the text the decision reads. A keep row writes `none: <reason>` here.
- `phase`: for open and converted rows, one of:
  - `02-event-cause`: cause of a dispatch or report event.
  - `03-fix-origin`: which tasks and steps belong to a fix plan.
  - `04-task-covers`: facts read from Done or task prose.
  - `05-event-links`: cause inferred from event position.
  - `06-report-marks`: verdict words and markers in report text.
  
  For keep rows, a dash.
- `status`: `open`, `converted` or `keep`.

A literal pipe in a cell is written `\|`.

Scanned line, repo-relative paths, comma separated:

    Scanned: agent-pipeline/tools/pipeline/example.py, agent-pipeline/tools/pipeline/other.py

## Rules

- Row key: file, symbol, kind and phase. A key appears once across all fragments.
- A decision belongs to one concern only. Check in this order: runtime-event-cause, runtime-fix-origin, runtime-report-marks, runtime-event-order.
- Runtime means the result changes a route, verdict, dispatch, retry, gate or merge. It goes to `runtime-*` fragments. Plan lint goes to `lint-*` fragments.
- The latest event of a task, and retry or skip resets, are keep.
- Plan lint that blocks a start or the plan check by reading prose for a fact the planner knows is open, phase `04-task-covers`.
- Lint of prose as prose, and parsing of a tool's own output format, are keep.
- Open and keep rows: the test checks that the path exists and that the symbol is defined in it. Python files: a def, class or assigned name, with `Class.member` for members. Other files: the symbol appears as a whole word.
- Line cite: for an open or keep row in a Python file, the number is a line inside a span of the symbol: from its first decorator line to its last body line. For another file, the cited line holds the symbol as a whole word. Converted rows skip the path, symbol and line check.
- Repoint: from the repo root, `python3 -I agent-pipeline/tools/tests/decision_cites.py FRAGMENT...` lists the wrong cites and exits 1 when there is one. With `--fix` it moves each wrong numeric Python cite to the def line of the nearest span; it changes only the number after the last colon of the first cell, and a second run changes nothing. A non-numeric cite or a cite in a non-Python file is set by hand.
- Keep rows need `none: <reason>` in field and a dash as phase.
