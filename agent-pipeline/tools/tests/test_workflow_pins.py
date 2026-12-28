"""GitHub Actions pins: every `uses:` in .github/workflows names a full commit SHA, the one recorded for that action."""

import glob
import os
import re
import sys
import unittest

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
WORKFLOWS = os.path.join(REPO, ".github", "workflows", "*.yml")
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)", re.MULTILINE)
SHA_REF = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
# Commit SHA per action, as recorded in the lead's pins table (ops-pins).
EXPECTED = {
    "actions/checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",
    "astral-sh/setup-uv": "36300bab3f61b84e19f32b6bd26b7897f3c7e951",
    "codecov/codecov-action": "303a32d7a59b442fa8d48b6a1cc6825c09c847a5",
    "actions/upload-artifact": "ea165f8d65b6e75b540449e92b4886f43607fa02",
    "actions/download-artifact": "d3f86a106a0bac45b974a628896c90dbdf5c8093",
}


def uses_refs(text):
    return USES.findall(text)


def unpinned(text):
    # Local actions (./path) have no ref; every remote action needs @<40 hex>.
    return [ref for ref in uses_refs(text) if not ref.startswith("./") and not SHA_REF.match(ref)]


def workflow_texts():
    out = {}
    for path in sorted(glob.glob(WORKFLOWS)):
        with open(path, encoding="utf-8") as f:
            out[path] = f.read()
    return out


class WorkflowPinTest(unittest.TestCase):
    def test_every_uses_line_is_a_commit_sha(self):
        texts = workflow_texts()
        self.assertTrue(texts, "no workflow files found")
        for path, text in texts.items():
            with self.subTest(path=path):
                self.assertEqual(unpinned(text), [])

    def test_tag_instead_of_sha_is_reported(self):
        # Mutation: one SHA swapped back to a tag must fail the same check.
        text = "jobs:\n  t:\n    steps:\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7\n      - uses: astral-sh/setup-uv@v7\n"
        self.assertEqual(unpinned(text), ["astral-sh/setup-uv@v7"])

    def test_short_sha_is_reported(self):
        self.assertEqual(unpinned("      - uses: actions/checkout@3d3c42e\n"), ["actions/checkout@3d3c42e"])

    def test_ci_sha_matches_recorded_pin(self):
        with open(os.path.join(REPO, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
            text = f.read()
        refs = [r for r in uses_refs(text) if not r.startswith("./")]
        self.assertTrue(refs, "ci.yml has no uses lines")
        for ref in refs:
            action, sha = ref.split("@", 1)
            with self.subTest(action=action):
                self.assertIn(action, EXPECTED)
                self.assertEqual(sha, EXPECTED[action])


CODECOV_ACTION = "codecov/codecov-action@303a32d7a59b442fa8d48b6a1cc6825c09c847a5"
CODECOV_GUARD = "success() && github.event.pull_request.head.repo.fork != true"  # no upload when a shard failed (no coverage.xml)
COMBINE_RUN = 'scripts/dev.sh cov --combine "$RUNNER_TEMP/cov" --cov-xml coverage.xml'


def ci_steps(job="checks"):
    with open(os.path.join(REPO, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
        workflow = yaml.safe_load(f)
    return workflow["jobs"][job]["steps"]


def dockerfile_arg(name):
    with open(os.path.join(REPO, "Dockerfile"), encoding="utf-8") as f:
        match = re.search(rf"^ARG {name}=(\S+)$", f.read(), re.MULTILINE)
    return match.group(1) if match else None


HADOLINT_SHA256 = "56de6d5e5ec427e17b74fa48d51271c7fc0d61244bf5c90e828aab8362d55010"


def step_running(job, text):
    return next(step for step in ci_steps(job) if text in step.get("run", ""))


class CiLintStepsTest(unittest.TestCase):
    def test_shellcheck_step_lints_the_runner_scripts(self):
        runs = [step.get("run", "") for step in ci_steps()]
        self.assertIn("shellcheck --severity=warning run.sh entrypoint.sh scripts/*.sh", runs)

    def test_hadolint_step_pins_release_and_checks_sha_before_run(self):
        run = step_running("checks", "hadolint --failure-threshold error Dockerfile")["run"]
        self.assertIn("releases/download/v2.12.0/hadolint-Linux-x86_64", run)
        self.assertIn(HADOLINT_SHA256, run)
        self.assertLess(run.index("sha256sum -c"), run.index("hadolint --failure-threshold error Dockerfile"))

    def test_node_step_runs_ux_shots_with_websocket_flag(self):
        step = step_running("checks", "node --test agent-pipeline/tools/test_ux_shots.js")
        self.assertEqual(step["env"]["NODE_OPTIONS"], "--experimental-websocket")


class CiTestBinariesTest(unittest.TestCase):
    def test_search_binaries_are_installed_before_the_tests_run(self):
        # lsp.textrefs runs `rg`, lsp.symbols runs `ctags`; the hosted runner image ships neither.
        # The coverage tests run in the cov-shard jobs, so each shard installs them before its run.
        runs = [step.get("run", "") for step in ci_steps("cov-shard")]
        tests_at = next(i for i, run in enumerate(runs) if "scripts/dev.sh cov --shard" in run)
        for package in ("ripgrep", "universal-ctags"):
            with self.subTest(package=package):
                installs = [i for i, run in enumerate(runs) if re.search(rf"apt-get install\b.* {package}(\s|$)", run)]
                self.assertTrue(installs, f"ci.yml cov-shard job does not install {package}")
                self.assertLess(installs[0], tests_at)


class DownloadChecksumTest(unittest.TestCase):
    def test_every_curl_step_checks_sha256_before_extracting(self):
        for job in ("checks", "secrets"):
            for step in ci_steps(job):
                run = step.get("run", "")
                if not re.search(r"^\s*curl\b", run, re.MULTILINE):
                    continue
                with self.subTest(job=job, step=step.get("name", run[:40])):
                    self.assertIn("sha256sum -c", run)
                    if "tar -x" in run:
                        self.assertLess(run.index("sha256sum -c"), run.index("tar -x"))

    def test_gitleaks_version_and_sha_match_dockerfile(self):
        version = dockerfile_arg("GITLEAKS_VERSION")
        sha = dockerfile_arg("GITLEAKS_SHA256_X64")
        self.assertTrue(version and sha, "Dockerfile has no gitleaks ARGs")
        for job in ("checks", "secrets"):
            env = next(step["env"] for step in ci_steps(job) if "GITLEAKS_VERSION" in step.get("env", {}))
            with self.subTest(job=job):
                self.assertEqual(env["GITLEAKS_VERSION"], version)
                self.assertEqual(env["GITLEAKS_SHA256_X64"], sha)


class CodecovUploadTest(unittest.TestCase):
    def test_cov_step_writes_coverage_xml(self):
        runs = [step.get("run", "") for step in ci_steps()]
        self.assertIn(COMBINE_RUN, runs)

    def test_upload_is_pinned_and_guarded_against_forks(self):
        steps = ci_steps()
        upload_index = next(i for i, step in enumerate(steps) if step.get("uses", "").startswith("codecov/"))
        upload = steps[upload_index]
        self.assertEqual(upload["uses"], CODECOV_ACTION)
        self.assertEqual(upload["if"], CODECOV_GUARD)
        self.assertEqual(upload["with"]["token"], "${{ secrets.CODECOV_TOKEN }}")
        self.assertEqual(upload["with"]["files"], "coverage.xml")
        self.assertEqual(steps[upload_index - 1].get("run"), COMBINE_RUN)


if __name__ == "__main__":
    unittest.main()
