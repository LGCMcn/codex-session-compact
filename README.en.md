# Codex Session Compact

[简体中文](README.md) · [MIT License](LICENSE) · [Skill workflow](skills/session-compact/SKILL.md)

Local context compaction and recovery for an **existing Codex desktop conversation**. Intended for `Error running remote compact task: invalid_prompt`, oversized history, and conversations stuck in repeated automatic compaction failures. Preserves the thread ID, replaces active history with a reviewed continuation summary, and retains a full offline backup.

**This is not a rate-limit bypass.** The local compaction step makes no remote compaction request. It can reduce repeated compaction requests, retries, and history carried into subsequent requests. It cannot bypass HTTP 429, RPM/TPM, usage quotas, subscription limits, or account restrictions. Summary authoring, diagnosis, and the recovery reply can still make ordinary requests and remain rate limited. Resetting local `tokens_used` rebuilds thread state; it does not reset billing or account quotas.

Unofficial community tool; not endorsed by OpenAI. It modifies local session files and SQLite projections. Unknown required schemas stop execution; matching fields does not guarantee compatibility with every application version. Windows is the main environment used for local recovery. Linux CI tests synthetic fixtures and installation, not desktop recovery across all platforms.

## One-command installation

Requirements: Python 3.10+; Windows PowerShell 5.1+ or PowerShell 7. Installation only copies the skill; **it does not compact or rewrite any conversation**.

Windows PowerShell:

```powershell
irm https://raw.githubusercontent.com/LGCMcn/codex-session-compact/v0.1.1/install.ps1 | iex
```

This downloads and executes the installer at the specified tag. Default destination: `~/.agents/skills/session-compact`. Review [install.ps1](install.ps1) and [install.py](install.py) if desired. Updates preserve the previous skill in `.session-compact-backups` outside the skills tree to avoid duplicate discovery.

With Git, on macOS / Linux / Windows:

```sh
git clone --branch v0.1.1 --depth 1 https://github.com/LGCMcn/codex-session-compact.git
cd codex-session-compact
python3 install.py
```

Use `python` instead of `python3` on Windows. Reuse an existing checkout when reinstalling. For an older or host-specific `.codex/skills` location:

```powershell
python install.py --skills-dir "$HOME/.codex/skills"
```

Open a new conversation and invoke `$session-compact`. If undiscovered, reopen the application. The skill display name is “会话压缩与恢复” (Session Compaction and Recovery). The installer does not change application settings.

## Usage

Use a **separate conversation**, avoiding a rewrite of the currently executing thread:

```text
Use $session-compact to compact and recover the conversation named "TARGET".
Preserve the latest requirements, current baseline, and unfinished work.
Then test whether the original conversation can reply successfully.
```

Chinese and English requests both work. Resolve ambiguous titles to the actual thread UUID. Installation alone does not authorize repairing threads; the user must identify the target. Explicitly request business tasks that should continue after recovery.

Workflow: identify thread → inspect current tasks and errors → review text summary → confirm idle and temporarily archive through the app → dry run → verify backups → compact locally and synchronize projections → restore visibility → validate original-thread reply.

**Success criterion:** the exact test turn reaches `completed` with `error=null` and correctly recalls the current baseline and pending work. A summary file, successful script exit, or idle status alone is insufficient. Send tests or continuation messages only with user authorization.

## Error coverage and rate-limit boundaries

Includes discovery keywords, not a claim that every listed error has been reproduced and fixed.

| Error / symptom | What it can do | Boundary |
| --- | --- | --- |
| `Error running remote compact task: invalid_prompt` | On supported layouts, replace the failing remote compaction step with a local text checkpoint and reload the thread | Primary scenario; other causes exist, so verify an actual reply |
| `Error running remote compact task`, repeated auto-compaction failures | Inspect errors, size, and tasks; attempt backed-up local recovery | No guarantee for every remote failure |
| `ContextLimit` / `PreTurn`, oversized history | Reduce active history and avoid carrying huge tool outputs or embedded images forward | A trigger does not prove the precise server-side cause |
| `context_length_exceeded` / `context_window_exceeded` / `maximum context length` / `too many tokens` | Reducing history may help when this history actually exceeds the context window | Diagnostic terms, not individual compatibility guarantees |
| `400 Bad Request` / `invalid_request_error` / `413 Payload Too Large` | Investigate history content or request size | Generic HTTP codes alone cannot establish recoverability |
| `stream disconnected before completion` | Distinguish compaction failures from ordinary reply failures and preserve evidence | Network or service outages require separate handling |
| `429 Too Many Requests` / `rate_limit_exceeded` / RPM / TPM | Local compaction makes no remote compaction requests, reducing extra requests and retries at this step | **Cannot remove actual rate limits**; reply tests remain limited |
| `insufficient_quota` / `usage limit reached` / `You have hit your usage limit` | Distinguish quota issues from context issues | **Cannot increase quotas or shorten reset periods** |
| `401` / `403` / `500` / `502` / `503` | Preserve errors for diagnosis | Does not fix authentication, authorization, or server availability |

See OpenAI’s [rate-limit guide](https://developers.openai.com/api/docs/guides/rate-limits) for API concepts. API quotas and Codex subscription limits are not interchangeable promises. See [official skills documentation](https://developers.openai.com/codex/skills) for skill discovery and locations.

## Direct script usage

Provide a real UUID and dedicated output directory. Data home defaults to `CODEX_HOME`, otherwise `~/.codex`; override with `--home`.

```powershell
python skills/session-compact/scripts/compact_session.py inspect --thread "<UUID>" --out "./recovery"
# Review inspection.json and write UTF-8 summary.md. Confirm idle and archive in-app, then dry-run:
python skills/session-compact/scripts/compact_session.py compact --thread "<UUID>" --summary "./summary.md" --out "./recovery"
# Review before applying. Then unarchive through the app and test the original thread:
python skills/session-compact/scripts/compact_session.py compact --thread "<UUID>" --summary "./summary.md" --out "./recovery" --apply
```

The script does not archive/unarchive, author summaries, or send model messages. The authorized host workflow handles those steps. If thread-control tools are unavailable, perform corresponding steps manually in-app. Do not edit the archived database field to simulate cache unloading, and do not assume every app version unloads on archive.

Requires `state_5.sqlite`, `thread_history_1.sqlite`, and `turn_metadata_1.sqlite` with checked fields. The first JSONL `session_meta.payload.id` must match the UUID. Before mutation it backs up all three databases, complete rollout, summary, and target state. It rewrites target history projections and local token counter. Exceptions trigger transaction rollback and an attempt to restore the rollout. Files and multiple databases are not a power-loss-atomic transaction; retain backups and do not overwrite whole databases in a running application.

Only the summary remains active, so verbatim recall of every detail is not guaranteed. Full history remains offline. Backups include entire databases and may contain other conversations’ private data. **Do not upload backups, diagnostic reports, session JSONL, or credentials to Issues.** This repository contains generic code and synthetic fixtures only.

## Tests and compatibility

```sh
python skills/session-compact/scripts/test_compact_session.py
python -m unittest discover -s tests -v
```

Ten compaction tests cover read-only inspection, dry runs, backups, target isolation, projection offsets, rollback, self-rewrite refusal, unarchived targets, unknown schemas, incorrect UUID / empty summary, and Windows replacement fallback. Five installer tests cover first installation, preserving previous versions, restoration after activation failure, invalid source paths, and ASCII-console output.

GitHub Actions runs synthetic tests on Windows / Ubuntu with Python 3.10 / 3.13, plus local PowerShell installation on Windows. CI never connects to real accounts or sends requests to real threads. Passing fixture tests is not proof of live recovery; verify that separately.

Redacted reproductions, schema differences, and tests are welcome. Run tests before contributing; avoid widening claims based solely on HTTP status codes.

## License and keywords

[MIT](LICENSE): use, modify, and distribute with the license notice retained; provided as-is without warranty.

Keywords: Codex, ChatGPT, session recovery, context compaction, local compact, invalid_prompt, remote compact task, ContextLimit, PreTurn, context_length_exceeded, context_window_exceeded, invalid_request_error, 413, 429, rate_limit_exceeded, insufficient_quota, stream disconnected, 上下文压缩, 原会话恢复, 压缩失败, 限流排查, one-command install, SQLite, JSONL, SKILL.md.
