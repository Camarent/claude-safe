# Go guidelines

Digest of Effective Go, Go Code Review Comments and Go Test Comments. Limits are our values (heuristic). The project's own CLAUDE.md wins.

## Structure and types
- Commands in the cmd folder hold flags and wiring only; the code lives in the internal folder. A package has one job and a name that says it: no `util`, `common` or `helpers`.
- Define an interface where it is used, keep it small (one to three methods), return concrete types. Do not add an interface for one implementation without a real seam.
- Dependencies come in through constructors. No package-level mutable state, no side effects in `init`.
- Make the zero value useful. Pass a struct by value unless it is changed, large or holds a lock; never copy a value with a `sync` type in it.
- Names: short in a small scope, `MixedCaps`, no `Get` prefix, no package name repeated in an identifier (`http.Server`, not `http.HTTPServer`).

## Errors
- Return an error as the last value and handle it once: wrap and return it, or log it, not both. Wrap with context: `fmt.Errorf("merge %s: %w", id, err)`.
- Test an error with `errors.Is` or `errors.As`, never by its text. No `panic` for an expected failure. No `_ =` on an error without a reason in a comment.
- Check the error of `Close` on a file you wrote.

## Concurrency and processes
- `context.Context` is the first parameter of a function that blocks; never store it in a struct.
- Every goroutine has an owner that stops it and waits for it (`errgroup`, `sync.WaitGroup`). The sender closes a channel.
- A subprocess runs with `exec.CommandContext`; set `Cmd.WaitDelay`, and kill the process group when it can start children.
- Read long lines with `bufio.Reader`: `bufio.Scanner` has a line length cap.

## Tests (TDD)
Cycle and rules are in base.md. Go forms:
- Run one test: `go test -run '^TestName$' -count=1`. The race detector (`go test -race`) needs a C compiler.
- Table-driven tests with `t.Run`; `t.Parallel()` where nothing is shared; `t.TempDir()`, `t.Setenv`, `t.Cleanup` for what a test makes.
- A failure message gives the input, the result and the wanted value: `Parse(%q) = %v, want %v`. `t.Fatal` only when the test cannot go on.
- Fakes over mocks. No `time.Sleep`, no real network: the synctest package for timer logic, `httptest` for HTTP.
- `testing.F` fuzz tests for parsers and round trips; keep the failing input it writes in the testdata folder.

## Size
| Metric | Limit |
|---|---|
| Lines per function | 60 |
| Cyclomatic complexity | 15 |
| Function parameters | 4, then a struct |
| Lines per file | split above 400 |

## Tooling (must be clean)
`gofmt -l .` prints nothing, `go vet ./...`, `golangci-lint run ./...`, `go test ./...`; `govulncheck ./...` for dependencies (it needs network). `go mod tidy` leaves no diff. Do not add `//nolint` without the linter name and a reason. Prefer the standard library to a new dependency.

## Check in review
A dropped error, an error compared by text, `%v` where `%w` is needed, a goroutine nobody waits for, a `Context` in a struct, `defer` in a loop, a nil map written to, an interface with one implementation and no seam, a loop over a map whose order reaches the output, a test with `time.Sleep`, a test that cannot fail.
