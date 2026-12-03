# Worker Supervisor Design

## Contract

`TrustedWorkerSpec` is adapter-owned and frozen. It accepts a command name with
fixed arguments, a working directory contained by an allowlisted root, a
small environment-variable allowlist, wall deadline, and maximum retained
output size. The submission API accepts only stdin text and an idempotency key.
It does not accept command paths, extra argv, cwd, or arbitrary environment
maps.

Subprocesses use argv arrays and `shell=False`, separated stdin/stdout/stderr,
and a new process group/session. Output is truncated with an explicit marker
after the configured byte limit. Environment values are never copied into
diagnostics; workers receive only named variables selected by their trusted
adapter. Captured output redacts allowlisted secret values and common API key,
OAuth token, and Bearer token patterns before it enters task snapshots.

## Lifecycle

| Supervisor state | Existing research lifecycle relationship |
| --- | --- |
| `QUEUED` | `ResearchJobStatus.QUEUED` |
| `RUNNING` | `ResearchJobStatus.RUNNING` |
| `READY` | successful process completion; map to `COMPLETED` only after the adapter validates its result envelope |
| `FAILED` | `ResearchJobStatus.FAILED` |
| `CANCELLED` | `ResearchJobStatus.CANCELLED` |

Zero exit code alone says only that the process exited successfully. It does not
mean a financial computation or its inputs are valid. Nonzero exit, spawn
failure, timeout, and cancellation are terminal and never produce `READY`.

Idempotency keys return the same task ID for the supervisor lifetime. A bounded
thread pool controls concurrent processes; `max_tasks` bounds active work.
Completed in-memory records are retained up to eight times the active task
limit, after which terminal records are pruned. Long-lived durable status
belongs in the existing application research stores, not here.

## Cancellation and recovery

Cancellation of queued work prevents execution. Running work is terminated as
a process group/tree. POSIX uses TERM followed by KILL after a bounded grace
period; Windows uses `taskkill /T /F`. The owning worker thread records the exit
and cleanup. A process start exception transitions directly to `FAILED`.
Supervisor process crashes are not recoverable from this in-memory primitive;
persisted experiment records retain their existing interrupted-run semantics.

## Security boundary

- No shell command interpolation.
- No caller-provided executable, cwd, or trailing argv.
- No wholesale environment inheritance.
- Secrets are not written to logs or snapshots.
- Paths must resolve inside an adapter-configured root.
- The supervisor does not expose file-read or broker APIs.
- Local process APIs alone do not create a filesystem, network, CPU, or memory
  sandbox. Do not run untrusted code without a platform sandbox.

## Verified limits

Fixture integration tests cover launch, stdin/stdout/stderr, nonzero exit,
timeout, cancellation, start failure, concurrency quota, and idempotency on the
current Windows host. They do not verify Linux/macOS signal behavior, Windows
Job Object isolation, memory/CPU quotas, or any upstream runtime.
