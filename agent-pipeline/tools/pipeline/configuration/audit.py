"""Audit settings: the sec-audit path, content and word rules, the docs-writes list, the auditor remit table and caps, with their
PROJECT_DEFAULTS entries (AUDIT_PROJECT_DEFAULTS; defaults.py merges them in)."""

# Opus sec audit runs only when the diff touches one of these (fnmatch on the repo path, or an added line matching SEC_AUDIT_CONTENT); `sec_audit_paths: ["*"]` = always.
SEC_AUDIT_PATHS = [
    "*auth*", "*login*", "*session*", "*secret*", "*token*", "*cred*", "*password*", "*crypt*", "*.env*", "*.pem",
    "*subprocess*", "*shell*", "*http*", "*server*", "*socket*", "*guard*", "*settings*", "*.json", "*.lock", ".git*", "*/.git*",
    "*.js", "*.ts", "Dockerfile*", "*/dockerfile*", "*.toml", "*hooks*", "*permission*", "*sandbox*",
    ".github/*", ".gitlab-ci*", "*compose*.y*ml", "*entrypoint*", "*install*.sh", "*deploy*", "*release*.sh",
]  # fmt: skip  # matched case-insensitively (path lowercased) with fnmatch
SEC_AUDIT_WORDS = (
    "net",
    "url",
    "path",
    "cmd",
    "exec",
)  # default list only: a word of the file's basename (split at non-alphanumerics), so `network.py` and `pathlib_x.py` do not hit but `exec_cmd.py` does
DOCS_WRITES = (
    "docs/",
    "CLAUDE.md",
)  # paths the final-docs writer edits (a trailing `/` = a folder): when the stage diff touches one, final-docs does not start beside the audits
SEC_CODE_EXTS = (
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".rs",
    ".go",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
    ".java",
    ".cs",
    ".rb",
    ".php",
    ".sh",
    ".kt",
    ".swift",
)  # the content scan reads these only (not docs)
SEC_AUDIT_CONTENT = (  # one alternative per reviewer escalation category; the `\b` binds only to the first group
    r"\b(subprocess|os\.system|Popen|exec[lv]?p?e?\(|eval\(|child_process|Command::new|shell=True|password|secret|api[_-]?key|token|https?://|socket|bind\(|chmod|os\.environ|getenv|innerHTML|dangerouslySetInnerHTML|pickle\.loads|yaml\.load|unsafe\s*\{|fetch\(|requests\.post|rmtree)"
    # path from input or outside the root; HTML, SQL, command text by concatenation
    r"|\.\./|os\.path\.join|<\w+>[\"']\s*\+|\bselect\b.+\bfrom\b|\binsert\s+into\b|[\"'](?:rm|bash|sh|curl|wget)\s[^\"']*[\"']\s*\+"
    # regex or parser fed external text; delete, overwrite or rename of data
    r"|\bre\.(?:search|match|fullmatch|compile|findall)\(|\.loads\(|fromstring\(|literal_eval\(|\.(?:remove|unlink|rename)\(|write_text\("
    # save format, schema, id or migration change; auth, secrets, network calls
    r"|\b(?:alter|create|drop)\s+table\b|schema|migrat|format_version|save_format|id_format|auth|urlopen\(|urllib\.request|httpx\."
)

# auditor remit: the topics (lowercase substrings) an auditor reviews from the Plan.md `## Acceptance checklist`; an item with none of them is not reviewed by that auditor.
# A role missing here (ux-reviewer) gets the whole checklist. the setting `auditor_remit` replaces this table.
AUDITOR_REMIT = {
    "sec-auditor": ("secret", "dependenc", "private", "injection", "history"),
    "arch-auditor": ("architect", "code health", "duplicat", "dead code", "module boundar"),
}
AUDITOR_MAX_TURNS = 40  # `claude --max-turns` for an auditor session (sec-auditor ran 64 turns, 116 tool calls, 57% of a phase's cost); the setting `auditor_max_turns`, 0 = no cap
AUDITOR_MAX_LIST_FILES = (
    60  # most changed-file names an audit brief inlines; a longer list goes to a file the brief points to; the setting `auditor_max_list_files`
)
AUDITOR_ESCALATE_MAX_TURNS = 80  # `--max-turns` of the Opus rerun after an auditor ESCALATE; the setting `auditor_escalate_max_turns`, 0 = no cap
AUDITOR_DIFF_PART_CHARS = 24000  # chars of one diff slice file the auditors read (diff_slices.py); the setting `auditor_diff_part_chars`
AUDITOR_DIFF_MAX_CHARS = 150000  # chars of the whole stage diff cut into slice files; a file past it is named as left out
AUDITOR_DIFF_PART_KEY = "auditor_diff_part_chars"  # the PROJECT_DEFAULTS key of the slice size
REMIT_MATCH_CHARS = 30  # a report line names a checklist item when it holds the first this-many characters of the item text (case-insensitive)
# A stage is small, with one combined arch audit instead of audit-sec and audit-arch, when its first audit round is within BOTH limits (audit_shape.py).
SMALL_BATCH_KEY = "small_batch_audit_max_tasks"  # the PROJECT_DEFAULTS key of the limit below
SMALL_BATCH_AUDIT_MAX_TASKS = 5  # `small_batch_audit_max_tasks` default: the most tasks, without fix-plan and documents-only ones; 0 = no combined audit
SMALL_AUDIT_LINES_KEY = "small_audit_max_lines"  # the PROJECT_DEFAULTS key of the limit below
SMALL_AUDIT_MAX_LINES = 600  # the most changed lines outside documents: a few tasks can still be a very large diff
AUDIT_DOCUMENTS_KEY = "audit_documents"  # the PROJECT_DEFAULTS key: globs of the files that do not count for the size, `*` also matches `/`
INSTRUCTION_FILES_KEY = "audit_instruction_files"  # set by `instruction_files` of pipeline.json: files that instruct an agent or a tool; they count as code
AGENT_FILE_NAMES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")  # files that coding agents read by their name (prepare_repo.py)
AGENT_FRONT_MATTER_RE = r"(?s)---(?=(?:(?!\n---).)*\nname:)(?=(?:(?!\n---).)*\ndescription:)"  # agent and skill files begin so
FRONT_MATTER_MAX_CHARS = 4000  # read of each file for it
AGENT_FILES_SHOWN = 5  # names in the line of cs-prepare-repo
EV_LANDED_GUARD = "landed_guard"  # orch.jsonl, no task: `what` did not start because the stage had landed (landing_guard.py)
EV_AUDIT_SHAPE = "audit_shape"  # orch.jsonl, no task: the fields of audit_shape.Shape, fixed by the first audit that starts or is skipped

SCANS_KEY = "scans"  # the PROJECT_DEFAULTS key: the scan commands that run before the audits (audit/scans.py)

AUDIT_PROJECT_DEFAULTS: dict = {
    SCANS_KEY: ["gitleaks detect --no-banner --redact"],  # a secret scan of the whole git history; the task gate scans only the changed files (gate_secrets.py)
    "auditor_max_turns": AUDITOR_MAX_TURNS,  # see above
    "auditor_escalate_max_turns": AUDITOR_ESCALATE_MAX_TURNS,  # see above
    "auditor_max_list_files": AUDITOR_MAX_LIST_FILES,  # see above
    AUDITOR_DIFF_PART_KEY: AUDITOR_DIFF_PART_CHARS,  # see above
    "auditor_remit": AUDITOR_REMIT,  # role -> remit topics; see above
    "sec_audit_paths": SEC_AUDIT_PATHS,  # see above; a project list replaces it
    SMALL_BATCH_KEY: SMALL_BATCH_AUDIT_MAX_TASKS,  # see above
    SMALL_AUDIT_LINES_KEY: SMALL_AUDIT_MAX_LINES,  # see above
    AUDIT_DOCUMENTS_KEY: ["*.md"],  # see above
    INSTRUCTION_FILES_KEY: [],  # see above
}

# audit tools (agent-pipeline/tools/audit): output caps, parser thresholds and exit codes
AUDIT_FOOTER_LIST_MAX = 30  # changed files named in the audit context footer before "(+N)"
AUDIT_QUOTED_TOKEN_MAX_CHARS = 120  # longest single-word quoted token of an audit message that is kept
AUDIT_PRINT_FINDINGS_MAX = 10  # findings printed per tool before "... +N more, see findings.json"
AUDIT_TOOL_FAILED_RC = 2  # audit_run exit code of a tool that is missing or crashed (1 = findings)
COMMAND_NOT_FOUND_RC = 127  # shell exit code of a command that is not on PATH
ESLINT_SEVERITY_ERROR = 2  # eslint JSON severity of an error (1 = warning)
LIZARD_CSV_MIN_COMMAS = 10  # comma count of a lizard CSV row (a line with fewer is not one)
LIZARD_CSV_MIN_FIELDS = 11  # fields of a lizard CSV row: nloc, ccn, ... up to the function name and line
BRIEF_MAX_CHARS = 6000  # brieflint: longest brief text before a warning to move reference text to a file slice
