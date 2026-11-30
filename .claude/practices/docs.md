# Docs

Docs hold intent only: why the code is shaped as it is, and what a reader must know before changing it.

- Changes do not go in docs. They go in the commit, the PR and the retro.
- No locators in docs: no file:line cites, no line numbers.
- Name code by symbol (function, class, constant), as plain names. Never a line number.
- File refs are markdown links, e.g. [briefs.py](../tools/pipeline/briefs.py). Symbols are plain names, not links.
- The file and symbol map comes from `lp nav` (`lp nav outline FILE`, `lp nav symbols NAME`), never from a committed doc.
- Devs, reviewers and fix tasks never edit docs, unless the task's Predicted paths name that doc. One final-docs step per feature does the rest.
- A task whose only Predicted paths are docs is the docs step of its stage.
