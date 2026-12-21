"""Constants of the joined-line check on markdown diffs (docs_join_check.py)."""

JOIN_MARKDOWN_SUFFIX = ".md"  # docs_join_check.py: only files with this suffix are checked
JOIN_DIFF_HEADER = "diff --git "  # docs_join_check.py: starts one file's section of a git diff
JOIN_NEW_FILE_HEADER = "+++ b/"  # docs_join_check.py: the new-side path line of a file section
JOIN_HUNK_HEADER = "@@"  # docs_join_check.py: starts one hunk of a file section
JOIN_DIFF_MAX_CHARS = 2000000  # docs_join_check.py: the diff the join check reads per repo, wider than JOB_DIFF_MAX_CHARS so a join past the reviewer's cut is still named (a cut here still ends the check)
JOIN_NOTE_TEMPLATE = "Joined line in {path}: a rewrap joined two lines, check the text kept every word: {text}"  # docs_join_check.py join_notes: one gate-output line per joined line
