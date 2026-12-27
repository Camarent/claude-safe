# Release step

The release step bumps the version, tags the landed commit, pushes the tag and creates a GitHub release. It is generic: the project describes its version files and tag in a `release` section of `pipeline.json`. The worked example is claude-safe's own section.

## Opt-in
- No `release` section and no `release_script` = no release step. No version bump, no tag, no release.
- `release_enabled` is true when either key is set.
- `release_script` is the older hook for a project whose version logic is a script (project-x keeps it). When both keys are set, `release_script` wins and the `release` section is not used. `release_problems` reports the clash so the lead removes one.

## The `release` section
| key | default | meaning |
|---|---|---|
| `version_files` | required, non-empty list | each entry `{path, pattern, count}`: `path` is repo-relative (no leading `/`, no `..`); `pattern` is a regex with exactly one named group `(?P<version>...)`; `count` (>= 1, default 1) is the number of matches the file must hold |
| `tag_pattern` | `v{version}` | tag of a version; must contain `{version}` |
| `types` | `{"feat": "minor", "fix": "patch", "perf": "patch", "chore": "patch"}` | commit type of the PR title -> level (`patch`, `minor`, `major`); any other type = no release |
| `extra_workflow` | `""` | a workflow file name under `.github/workflows` that builds files for the release (see the tag workflow below) |

`release_entries` fills the defaults and raises a `ConfigError` that names the bad key.

claude-safe's section (`pipeline.json`, the worked example):

```json
"release": {
  "version_files": [
    {"path": "pyproject.toml", "pattern": "^version = \"(?P<version>[^\"]+)\"", "count": 1},
    {"path": "uv.lock", "pattern": "name = \"claude-safe-pipeline\"\\nversion = \"(?P<version>[^\"]+)\"", "count": 1}
  ],
  "tag_pattern": "v{version}",
  "extra_workflow": ""
}
```

Both files must hold the version, one match each. `types` is not set, so the defaults apply.

## When a release is due
- The level comes from the PR title, a conventional title `type(scope)!: description` (`title_level`).
- A `!` after the type, or the text `BREAKING CHANGE` in the title, = `major`.
- Otherwise the level is the type's entry in `types`. `docs`, `test` and other types not in `types`, and any title that is not conventional, = no release. No bump and no tag.
- A `release: patch|minor|major` line in a TASKS.md of the stage (or of a phase of the feature) can only raise the level. It never lowers it (`_due_level`).
- The changelog entry text comes from the `pr-title` lines in TASKS.md. For a repo with a `CHANGELOG.md` (generic mode), a stage with no usable `pr-title` line stops the release with `Blocked` (`_changelog_entry` in `pr_release.py`); nothing is written then. Every stage that releases from such a repo needs a `pr-title` line.
- The release step after the merge reads the title from TASKS.md again (`_due_level`), not from the edited PR title. Keep the TASKS.md `pr-title` equal to the merged PR title, or the level the release step sees can differ from the one the PR shows.

## Step order
1. `version-bump` (`_version_bump`) runs on the stage branch before `pr-ready`. It writes the new version to every `version_files` entry and commits `chore(release): vX.Y.Z`. When the repo has a `CHANGELOG.md` (generic mode only; a `release_script` project keeps its own entry), the same commit adds a `## [X.Y.Z] - DATE` section above the newest one (`release_changelog.py`). The bullets are the `pr-title:` texts of the task lists of the stage (`_pr_titles`): its own TASKS.md, and for a stage inside phases also every phase's and the feature's TASKS.md. Commit subjects are never read. `feat` under Added, `fix` under Fixed, other types under Changed; `chore`, `build`, `ci`, `test` and non-conventional titles are left out. A section for that version already in the file is never replaced.
2. `release` (`_release`) runs after the squash-merge of the PR:
   - it reads the version of the landed commit and tags that commit with `tag_pattern`; the tag is the squash SHA of the merged PR (the release branch head for a repo with no PR);
   - it pushes the tag (`_github_release`);
   - it creates the GitHub release with `gh release create <tag> --verify-tag`. The notes are the CHANGELOG section of the version when the file has one; otherwise GitHub generates them from the merged PRs since the previous tag (`--generate-notes`, `--notes-start-tag` set to the previous tag).
   - a repo with no PR flow gets the tag only, no release.
3. Nothing lands and the release head is already tagged: the step reports no release. An existing tag on the same commit is reused; a tag on another commit blocks the step. An existing GitHub release is reported, not created again.

## Tag workflow template
`agent-pipeline/skills/prepare-repo/release-tag.yml` is a tag-triggered build workflow. The pipeline creates the release; the workflow only attaches files to it with `gh release upload --clobber`.
- Copy it to `.github/workflows/<name>.yml`, replace the BUILD step, and set `extra_workflow` to that file name.
- Its tag filter must equal `tag_pattern` (the template uses `v*.*.*`).
- `_release` stops with a `Blocked` error when `extra_workflow` is not a tracked file at the landed commit.

## Prepare-repo check
`cs-prepare-repo --check --dir <repo>` prints the `release_problems` lines: a bad section (the `ConfigError` text), both keys set, a `version_files` path missing, a pattern whose match count is wrong or whose versions disagree, and an `extra_workflow` file missing under `.github/workflows`. A repo with no `release` key gets no line. `--check` exits 1 when there are lines and changes nothing.

## First release of a repo (manual)
The first release of a repo with no tag is cut by the stage's own finish phase: put `0.0.0` in the version files and write `release: minor` in TASKS.md, so the first tag is `v0.1.0`. If the tag exists but its release page does not, the lead creates the page by hand, after the owner's word:

```
gh release create v0.1.0 --verify-tag --generate-notes
```
