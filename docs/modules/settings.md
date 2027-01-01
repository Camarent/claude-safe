# settings

## What this file is

One file, `pipeline.json`, in the root of the repo. It states facts about the project: which commands check it, how its tests run, what its CI covers, where its result goes. How the pipeline works is not set here: a name for that, such as a turn cap or a switch of a step, is ignored, and a line says so.

## The smallest file that works

```json
{"checks": {"task": [{"name": "check", "cmd": "make check"}]}}
```

## The keys

Every key is optional. These stop a run with an error that names the file and the key: an unknown key inside a block, an unknown field of a check, a value of the wrong kind, a file that is not valid JSON, a key that stands twice, and a top-level key that is a known one in other case or one letter away (`Checks`, `check`). Any other unknown top-level key is ignored, and the start commands name it.

In a file with one of these keys (`guidelines` and `release` alone do not count) parallel tasks each work in their own checkout. An old file needs `"worktrees": true` for that; `"worktrees": false` switches it off in both forms.

| Key | Meaning | Example |
|---|---|---|
| **Identity and layout** | | |
| `env` | Variables every command needs. `.`, `..` and a value with a `/` are paths, and a relative one counts from the repo: write `./<file>` for a file in the root. A URL and a plain word stay as written | `{"APP_CONFIG": "./<file>", "MODE": "test"}` |
| `tools` | Programs an agent may run beyond those the pipeline allows. An entry is the first words of a command; a `/` at the end means anything in that folder | `["wasm-pack", "bash tests/"]` |
| `seed` | Build outputs to copy into a fresh checkout | `["<build folder>/app"]` |
| `nested_repos` | `dir`: folder of git repos inside this one, with a `/` at the end. `ignore`: paths those repos must ignore | `{"dir": "workspace/", "ignore": ["tmp"]}` |
| **Commands** | | |
| `setup` | Makes a fresh checkout ready. Runs in every new one | `["npm ci"]` |
| `build` | Runs after `setup` where the whole product must run: the acceptance step | `["npm run build"]` |
| `format` | With `{files}` (the changed files) the commit script runs it; without, the dev agent is told to run it | `"ruff format {files}"` |
| `quick_check` | A check of a few seconds, run at each commit | `"make quick"` |
| `checks` | `task` runs for each task, `merge` at each merge, `final` once per feature. Entries have `name`, `cmd` and optional `parallel`: checks of one group run together. An entry named `links` is also the docs link check | see above |
| `test_files` | How to run named test files: file pattern to command. The first pattern that matches wins, and `*` also matches `/` | `{"*.py": "pytest {files}"}` |
| **Languages** | | |
| `guidelines` | The project's own rule file for a language. The languages themselves are detected | `{"python": "<rule file>"}` |
| **Branch, release, CI** | | |
| `branch` | The branch that work is merged into. Only when git does not show it | `"main"` |
| `release` | Where the version stands, and the tag pattern ([release](../release.md)) | see the full example |
| `publish` | The places the result goes to, by name ([below](#where-the-result-goes)). Without it nothing is ever published | see below |
| `ci` | `use_for_gates`: false when the repo's CI must not be waited for, for example for lack of CI minutes; default true. `covers_final`: CI runs the `final` checks. `optional`, `required`: names of CI checks. `only`: commands that only CI runs. `path`: where CI finds programs | `{"covers_final": true, "only": ["curl"]}` |
| **UI** | | |
| `ui` | `paths`: files that are UI. `flows`: the flows file. `serve`: commands that start the dev server. `own_browser_tests`: true when the checks of the project, here or in CI, test the UI in a browser; no browser session of the pipeline then runs at the end of a stage | `{"serve": ["npm run serve"]}` |
| **Public repo** | | |
| `public` | `words`: words that must not appear. `skip`: files that are not scanned. `name_hashes`: hashes of private names. `root_files`: files that may hold a root-home path | `{"words": [".internal"]}` |
| **Limits** | | |
| `limits` | `command_s`: seconds the slowest command of the project may take. Without it setup and acceptance commands have 900, checks 1800 | `{"command_s": 3600}` |

`ci.use_for_gates` false wins over `ci.covers_final`: the final checks then run on this host.

There is no key for secrets. They reach a command through `env`, so keep the file out of git when it holds one.

## Which command runs when

| Moment | Commands | Who runs them |
|---|---|---|
| New checkout | `seed` is copied, then `setup` | the pipeline |
| Commit of a task | `format` with `{files}`, `quick_check` | the commit script |
| Task | the task's own tests, `test_files` for the changed test files, `checks.task` | the pipeline |
| Merge | `checks.task`, `checks.merge` | the pipeline |
| End of a feature | `checks.task`, `checks.merge`, `checks.final` | the pipeline, or CI with `ci.covers_final` |
| Acceptance | `setup`, `build`, then the checklist of the plan | the pipeline |
| A `Test:` line whose runner is missing | `build`, then the line once more | the pipeline |
| After the push of the merged feature | `build` and `run` of each `publish` target that the plan names | the pipeline |

## Where the result goes

`publish` names each place the finished product goes to: a web server, a package registry, a page on claude.ai. A target is published only when the plan names it, on a line `PUBLISH: <name>` of its `TASKS.md`, after the merge and the push. A change of a file that a target is built from needs such a line, or `flags: no-publish`; `cs-plan check` says so.

```json
"publish": {
  "site": {"build": "npm run build", "run": "make deploy", "url": "https://example.org"},
  "package": {"run": "npm publish"},
  "report": {
    "cwd": "report",
    "build": "make pages OUT={out}",
    "artifact": "https://claude.ai/artifact/<id>",
    "page": "{out}/index.html",
    "files": {"data.json": "{out}/data.json"}
  }
}
```

- Each target has either `run`, a command that publishes, or `artifact`, the address of a Claude artifact that a publisher session fills.
- With `run`: `build` runs first when it is there. `url` is where the result shows; the live check opens it.
- With `artifact`: `build` makes the page, `page` is the file to publish and `files` maps each further published path to its file.
- `cwd` is a folder inside the repo, the root when it is not there. `{out}` is a scratch folder of the run.
- A command is one command without a shell: put a chain in a script of the project. The commands of a `run` target get the environment of the driver, with the variables of `env` added to it; a password belongs there or in the program's own settings, not in the command.
- A command that runs past the time limit (`limits.command_s`) is stopped with every process it started.
- When one target fails, a retry of the step leaves out the targets that were already published in this stage. Write a `run` command so that it is still safe to repeat: one that failed halfway or was stopped runs again from its start.

## A full example

```json
{
  "tools": ["wasm-pack", "npm", "bash tests/"],
  "seed": ["<build folder>/app"],
  "nested_repos": {"dir": "workspace/", "ignore": ["materials"]},
  "setup": ["npm ci"],
  "build": ["make wasm"],
  "format": "scripts/dev.sh fix {files}",
  "quick_check": "scripts/dev.sh quick",
  "checks": {
    "task": [
      {"name": "lint", "cmd": "npm run lint", "parallel": "js"},
      {"name": "test", "cmd": "npm test", "parallel": "js"},
      {"name": "clippy", "cmd": "cargo clippy --workspace -- -D warnings"}
    ],
    "merge": [{"name": "integration", "cmd": "cargo test --workspace"}],
    "final": [{"name": "links", "cmd": "make links"}]
  },
  "test_files": {
    "*.test.js": "node --test {files}",
    "tests/*.sh": "bash {files}"
  },
  "ci": {"covers_final": true, "only": ["gh release", "curl"], "path": "/usr/bin:/bin:/opt/cargo/bin"},
  "ui": {"paths": ["web/*.js", "web/styles/*.css"], "serve": ["npm run serve"]},
  "release": {
    "version_files": [{"path": "package.json", "pattern": "^  \"version\": \"(?P<version>[^\"]+)\"", "count": 1}],
    "tag_pattern": "v{version}"
  }
}
```

## What the pipeline finds out itself

- The languages, the branch to merge into where git shows it, and the load this host can take.
- Whether a session it starts can use a browser: browser tools, or Chrome or Chromium with `node` on this host. Without either the browser check is recorded as not done.
- The exit code with which a test runner says that it found no test.
- Secrets in the changed files: `gitleaks` runs before the audits, with the repo's own gitleaks config when it has one.
- The git repos inside this one, for the code search.

## Check and rewrite your file

- `cs-prepare-repo --check --dir <repo>` lists what is missing. `cs-plan check`, `cs-plan run` and `cs-wave run` name each old or unknown key too, for example ``pipeline.json: `gates` is now `checks.task` ``. These lines change no result. Sessions that the pipeline starts do not get them.
- `cs-prepare-repo --migrate --dir <repo>` prints the file in the new form and writes nothing. It also names each setting it leaves out, with the reason. The output holds every value, those of `env` too, so the command refuses to run in an agent session of the pipeline. Keep a copy of the old file until the first run is green.

A rewritten file loads to the same settings as the old one. An old name that the new form cannot say yet stays at the end of the file, and a line says what becomes of it. Leave it there until then, because without it the pipeline would act differently.

## Old names

Both forms work, also in one file. When a file gives a fact in both, the new key is used and a line says so. What becomes of each old name: [removed.py](../../agent-pipeline/tools/pipeline/configuration/removed.py). What the names mean: [internal settings](settings-internal.md).
