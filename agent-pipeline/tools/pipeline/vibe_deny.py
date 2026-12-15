"""vibe_deny: the deny texts of the Vibe bash and write guard that name the way out of a refusal.

A refusal is the refusal, the allowed form and one concrete example. A repeat of the same refusal keeps only the text before RETRY_MARK (vibe_confine._again_reason).
"""

RECURSIVE_ALLOWED_FORM = "name the files with Vibe's grep tool or bash, or a glob such as `DIR/*.md`, inside the worktree, the pipeline read dirs or the project work dir; no -r elsewhere"
RETRY_MARK = "Do not retry it in another form. "
CD_EXAMPLE = "`cd DIR && ls`, with DIR a plain path under the worktree."
FIND_SHAPE_WORDS = ("-maxdepth", "-o", "-or")  # find options of a search over several names or a depth: the refusal names the find example in this shape
FIND_SHAPE_EXAMPLE = "`find {worktree} -maxdepth 2 -name '*.md' -o -name '*.py'`, a find inside the worktree with -maxdepth and -o, no action."


def _retryable(refusal, example) -> str:
    """-> REFUSAL (the refusal and the allowed form), then RETRY_MARK, then EXAMPLE. Every repeatable deny text is built here, so _again_reason keeps only the text before the mark on a repeat."""
    return f"{refusal} {RETRY_MARK}Example: {example}"


def _recursive_deny(name, worktree="", segment="", words=()) -> str:
    """-> the deny text for a recursive search by the command NAME (`grep`, `ls`, `find`): the approval a headless run cannot give, and the way out. SEGMENT, when named, is the refused command of a compound line, quoted so the line's other parts are not blamed. WORDS, the refused command's words, pick the find example in the shape it was written in (FIND_SHAPE_WORDS). The example is one command inside WORKTREE when it is named (a search aimed at the main checkout); the text before RETRY_MARK is the one-line form."""
    if not worktree:
        example = "`ls DIR`, then `grep PATTERN DIR/one.md DIR/two.md`."
    elif name == "ls":
        example = f"`ls {worktree}`, the worktree as an absolute path, with no -R."
    elif name == "find" and any(w in FIND_SHAPE_WORDS for w in words):
        example = FIND_SHAPE_EXAMPLE.format(worktree=worktree)
    elif name == "find":
        example = f"`find {worktree} -name '*.md'`, a find inside the worktree with no action."
    else:
        example = f"`grep -n needle {worktree}/README.md`, a file inside the worktree, with no -r."
    head = f"segment `{segment}` is refused: " if segment else ""
    return _retryable(
        f"{head}`{name}` with a recursive option needs an approval that this run cannot give, so it is refused. Allowed: {RECURSIVE_ALLOWED_FORM}.",
        example,
    )
