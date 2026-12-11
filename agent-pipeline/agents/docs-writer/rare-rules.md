# docs-writer: rare rules

## Large source files (over ~300 lines)

Files up to ~300 lines: read whole. Larger ones: `grep -n` for definitions, exports and entry points, then Read slices (offset/limit) around the hits. Do not skip the biggest files (they hold the real logic), but never load one whole.

## DOCS-STALE notes (update mode)

The lead may pass `DOCS-STALE` notes in `update` mode: verify each against the code, then fix the doc.
