"""Names of the public-words gate: the pipeline.json setting that lists words the public docs must not contain, and the environment variable that overrides it."""

PUBLIC_FORBIDDEN_WORDS_KEY = "public_forbidden_words"  # pipeline.json key: list of words no tracked text file may contain (case-insensitive)
ENV_PUBLIC_FORBIDDEN_WORDS = "PIPELINE_PUBLIC_FORBIDDEN_WORDS"  # comma-separated words; set: overrides the pipeline.json key
PUBLIC_FORBIDDEN_WORDS_DEFAULT: list[str] = []  # the key when pipeline.json does not set it: no words, so the gate finds nothing
PUBLIC_BINARY_SNIFF_BYTES = 8192  # the scan skips a tracked file whose first this-many bytes hold a NUL byte (binary)
PUBLIC_WORDS_BASELINE_KEY = "public_words_baseline"  # pipeline.json key: path (repo-relative) of the file listing accepted hits, one hit key per line
PUBLIC_WORDS_BASELINE_DEFAULT = "docs/public-words-baseline.txt"  # the baseline when pipeline.json does not set the key; missing file = empty baseline
PUBLIC_WORDS_SKIP_FILES_KEY = (
    "public_words_skip_files"  # pipeline.json key: repo-relative files the scan skips (the file that holds the word list would match itself)
)
PUBLIC_WORDS_SKIP_FILES_DEFAULT = ["pipeline.json"]  # the skip list when pipeline.json does not set the key
PUBLIC_NAME_HASHES_KEY = (
    "public_name_hashes"  # pipeline.json key: sha256 hex digests of lowercased private names; a lowercase token that hashes to one is a private-name hit
)
PUBLIC_NAME_HASHES_DEFAULT: list[str] = []  # the key when pipeline.json does not set it: no names, so no private-name hit
PUBLIC_ROOT_ALLOWED_FILES_KEY = "public_root_allowed_files"  # pipeline.json key: repo-relative files that may hold a root-home path outside .claude
PUBLIC_ROOT_ALLOWED_FILES_DEFAULT: list[str] = []  # the key when pipeline.json does not set it: no file is allowed
PUBLIC_INTERNAL_PATHS_KEY = "public_internal_paths"  # pipeline.json key: repo-relative path prefixes whose tracked files are internal (not for the public repo)
PUBLIC_INTERNAL_PATHS_DEFAULT: list[str] = []  # the key when pipeline.json does not set it: no internal path
PUBLIC_HOME_PREFIX = "/" + "home/"  # a line holding this prefix is a home-path hit; split: this file is tracked, so the scan would find it written whole
PUBLIC_ROOT_HOME_PREFIX = (
    "/" + "root/"
)  # a line holding this prefix, not followed by PUBLIC_ROOT_CLAUDE_DIR, is a root-path hit; split: this file is tracked, so the scan would find it written whole
PUBLIC_ROOT_CLAUDE_DIR = ".claude"  # the one root-home directory that is allowed in every file
