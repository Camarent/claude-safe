# settings

## What this file is

One file, `pipeline.json`, in the root of the repo. It states facts about the project: which commands check it, how its tests run, what its CI covers, where its result goes. How the pipeline works is not set here: a name for that, such as a turn cap or a switch of a step, is an error.

## The smallest file that works

```json
{"checks": {"task": [{"name": "check", "cmd": "make check"}]}}
```

## The keys

Every key is optional. These stop every command with an error that names the file and the key: a name that is not in this table, also one inside a block, an unknown field of a check, a value of the wrong kind, a file that is not valid JSON, and a key that stands twice. There is one line per wrong name at the top level, and it says what to write instead.

Parallel tasks each work in their own checkout.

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
| `checks` | `task` runs for each task, `merge` at each merge, `final` once per feature. Entries have `name`, `cmd` and optional `parallel`: checks of one group run together. An optional `contains` lists the names of checks whose whole work this one does too, so they do not run beside it ([gates](gates.md)). An entry named `links` is also the command the docs step runs to check links | see above |
| `test_files` | How to run named test files: file pattern to command. The first pattern that matches wins, and `*` also matches `/` | `{"*.py": "pytest {files}"}` |
| **Languages** | | |
| `guidelines` | The project's own rule file for a language. The languages themselves are detected | `{"python": "<rule file>"}` |
| **Branch, release, CI** | | |
| `instruction_files` | Files that instruct an agent or a tool, for example prompts: an entry without a `/` names a file or a folder at any depth, one with a `/` a path from the root, `*` also matches `/`, and `**/` at the start stands for any depth, the root too. An entry with a `.` or `..` part is an error, apart from one `./` at the start. The audits judge them as code; without this key a prompt in a `.md` file counts as a document | `["<prompts folder>/", "CLAUDE.md"]` |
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

## Check your file

`cs-prepare-repo --check --dir <repo>` exits 1 and lists what is missing, or exits 2 and names every wrong name in the file. So does each command that reads the file, such as `cs-plan check` and `cs-wave run`: it stops before it starts anything.

## Old names

A file with names of the old form stops with a line for each, for example:

```
pipeline.json: `gates` is now `checks.task`
pipeline.json: `final_gates` is now `ci.covers_final`: true for `ci`, false for `local`
pipeline.json: `max_tasks` is set by the pipeline itself; delete it
pipeline.json: `full_test` is gone: name its commands in `checks`
```

Rename the key as the line says, or delete it. What the names of the pipeline itself mean: [internal settings](settings-internal.md).
