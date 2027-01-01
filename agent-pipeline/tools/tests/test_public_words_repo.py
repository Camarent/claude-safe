"""public-words gate on this repo: the word list in pipeline.json, the empty baseline, a clean scan of the tracked files, and the skip list."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import configuration, public_words
from pipeline.configuration import project_file

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
# Split literals: this file is itself tracked, so the scan would find the words written whole.
EXPECTED_WORDS = (
    "ka" + "ta",
    "do" + "jo",
    "model-" + "host",
    "model-" + "net",
    "strat" + "a.key",
    "prox" + "mox",
    "tail" + "scale",
    "wire" + "guard",
    os.sep + "home" + os.sep,
    "tit" + "ov",
    "kir" + "ill",
)


def _load_pipeline():
    with open(os.path.join(REPO, "pipeline.json"), encoding="utf-8") as f:
        return project_file.read_internal(f.read())


class T(unittest.TestCase):
    def test_c1_pipeline_json_lists_only_the_generic_word(self):
        # The private words were removed from the tracked list on purpose (they would sit in the public history);
        # the tracked list keeps the machine-path word, and the private words belong to the owner's local list.
        words = _load_pipeline()[configuration.PUBLIC_FORBIDDEN_WORDS_KEY]
        self.assertIn(os.sep + "home" + os.sep, words)
        for word in EXPECTED_WORDS:
            if word != os.sep + "home" + os.sep:
                self.assertNotIn(word, words)

    def test_c2_baseline_holds_no_private_name(self):
        # root-path and home-path hits are baselined; a private-name or internal-path hit has an empty
        # text and is never a key, and no key line may hold the private name itself (split literal)
        baseline = public_words.read_baseline(os.path.join(REPO, configuration.PUBLIC_WORDS_BASELINE))
        self.assertEqual({k for k in baseline if "private-name" in k or "internal-path" in k}, set())
        for key in baseline:
            self.assertNotIn("ka" + "ta", key)

    def test_c3_tracked_files_have_no_forbidden_word(self):
        data = _load_pipeline()
        words = data[configuration.PUBLIC_FORBIDDEN_WORDS_KEY]
        skip = data.get(configuration.PUBLIC_WORDS_SKIP_FILES_KEY, configuration.PUBLIC_WORDS_SKIP_FILES_DEFAULT)
        self.assertEqual(public_words.records(REPO, words, skip), [])

    def test_c4_mutation_tracked_word_is_reported(self):
        word = "ka" + "ta"
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["git", "-C", td, "init", "-q"], check=True, capture_output=True)
            with open(os.path.join(td, "notes.txt"), "w", encoding="utf-8") as f:
                f.write(f"one line with {word} in it\n")
            subprocess.run(["git", "-C", td, "add", "-A"], check=True, capture_output=True)
            found = public_words.records(td, [word])
        self.assertEqual([(rel, n, w) for rel, n, w, _text in found], [("notes.txt", 1, word)])

    def test_c6_tracked_files_have_no_private_name_or_internal_path(self):
        # Under the real pipeline.json the rule scan of every tracked file must give no private-name
        # and no internal-path record: those carry an empty text, so the baseline can never hold them.
        data = _load_pipeline()
        skip = data.get(configuration.PUBLIC_WORDS_SKIP_FILES_KEY, configuration.PUBLIC_WORDS_SKIP_FILES_DEFAULT)
        found = public_words.rule_records(
            REPO,
            data.get(configuration.PUBLIC_ROOT_ALLOWED_FILES_KEY, configuration.PUBLIC_ROOT_ALLOWED_FILES_DEFAULT),
            data.get(configuration.PUBLIC_NAME_HASHES_KEY, configuration.PUBLIC_NAME_HASHES_DEFAULT),
            configuration.PUBLIC_INTERNAL_PATHS,
            skip,
        )
        self.assertEqual([rec for rec in found if rec[2] in ("private-name", "internal-path")], [])

    def test_c5_skip_list_excludes_the_word_list_file(self):
        word = "ka" + "ta"
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["git", "-C", td, "init", "-q"], check=True, capture_output=True)
            with open(os.path.join(td, "pipeline.json"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"public_forbidden_words": [word]}))
            subprocess.run(["git", "-C", td, "add", "-A"], check=True, capture_output=True)
            self.assertEqual(public_words.records(td, [word], configuration.PUBLIC_WORDS_SKIP_FILES_DEFAULT), [])
            self.assertEqual([rel for rel, *_ in public_words.records(td, [word])], ["pipeline.json"])
