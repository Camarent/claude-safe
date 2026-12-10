# Why a dev session is cut with reason "driver stopped"

Scope: dev sessions that end after 10 to 15 minutes with the session_end reason `driver stopped` and no report. Sources: the `session_end` events of the stage logs of the project-x checkout (`<project-x>/.work/<stage>/orch.jsonl`), the `session` events of `metrics.jsonl`, and the pipeline code.

## Finding 1: the reason means a stop signal reached the driver

- The reason `driver stopped` is set only when the session result carries `stopped`. The result carries `stopped` only when the module flag `STOPPING` is set. The flag is set only in the signal handler of `kill_on_signal` (module `claude_proc`).
- `kill_on_signal` handles `SIGTERM`, `SIGINT` and `SIGHUP` (the `STOP_SIGNALS` setting). `SIGHUP` is ignored when the driver is container init. The handler sets `STOPPING`, kills every live session group with `SIGKILL`, and raises `SystemExit(128 + signum)`.
- So each `driver stopped` cut means a stop signal reached the driver process while its dev session ran. The timeout is not the cause: a wall-cap timeout gives reason `wall cap`, not `driver stopped`.

## Finding 2: exit code 4 is not the stop path

- Exit code 4 is `EXIT_BLOCKED` (module `configuration/layout`). Plan and wave commands return it when a run stops blocked and goes back to the lead.
- A driver stopped by a signal exits with `128 + signum`, not 4. The brief's premise that the driver "exits 4 by itself" therefore does not match the code. No exit record is written to the stage logs, so the real exit code of the driver process is not in the evidence. This is unverified.

## Finding 3: the timer is not the cause

- `SESSION_TIMEOUT_S` is 1800 s. The cut sessions ran 10 to 15 minutes, well under that cap.
- Checked in relay-json `metrics.jsonl` (field `seconds`): a56 653.4 s, a59 624.3 s, a63 703.9 s, a57 879.6 s. Each `session_end` event has reason `driver stopped`.
- The `turns` field is 60 on these sessions. No turn-cap reason was logged, so the turn cap did not end them.

## Evidence on the cut events

- relay-json `orch.jsonl`: 8 `session_end` events. Seven have reason `driver stopped` (a56, a57, a59, a60, a61, a62, a63). One is `VERDICT: BLOCKED` (a164).
- relay-json `orch.jsonl` and `metrics.jsonl` contain no signal name, sender pid or exit code. No log line in the stage directory mentions `SIGTERM`, `SIGINT` or `SIGHUP` (the only matches are in patch files).
- test-speed-2 `orch.jsonl` has no `session_end` events, so the ids quoted in the brief for that stage (a25, a29, a33, a154, a164) could not be checked here.
- `driver stopped` appears in `orch.jsonl` of about 40 project-x stages (141 matches in 43 files). The counts were not broken down by stage.

## What the pipeline does with a signal

- The pipeline sends no signal to the driver. `kill_group` and `kill_all` send `SIGKILL` only to the session groups the driver started, and sessions start in their own group (`start_new_session`).
- Searched in the pipeline code, with no match outside tests: `os.kill`, `send_signal`, `terminate`, `alarm`, `pkill`, `killall`. The project-x checkout has no `pkill` or `killall` in its scripts or source.
- The driver therefore receives its stop signal from outside the pipeline code. The candidates, not proven: `SIGHUP` when the shell or tool session that started the run closes (only possible if the driver was started in a foreground shell), or a signal sent by a process outside the pipeline (for example a dev Bash command that kills by name). Neither can be confirmed from the logs.

## Verdict

No confirmed pipeline defect that causes the cut. The cause is an external stop signal to the driver process. The evidence does not name the sender.

A pipeline defect does exist in the diagnostics: `kill_on_signal` does not record which signal arrived or who sent it. It only sets the flag and kills groups. Change the `stop` handler in `kill_on_signal` (module `claude_proc`) to append the signal number, the sender pid and the time to the stage log before it kills the groups. That lets the next cut name its source.

## Checked list

- `claude_proc.py`: `kill_on_signal`, `kill_all`, `kill_group`, `STOPPING`.
- `claude.py`: `_session_result` (the `stopped` result and the timeout result), `_wait`.
- `driver.py`: `session_end_reason`, `_session_end`, the stop path around the wave pool.
- `configuration/layout.py`: `EXIT_BLOCKED`. `configuration/tuning.py`: `STOP_SIGNALS`. `configuration/limits.py`: `SESSION_TIMEOUT_S`, `SESSION_END_STOPPED`.
- Stage logs in project-x: relay-json `orch.jsonl` and `metrics.jsonl`; test-speed-2 `orch.jsonl`; the `driver stopped` count across project-x `.work`.
- Not checked: the session transcripts of the cut dev sessions, the driver's own process exit codes, the shell or tool session that started each run.
