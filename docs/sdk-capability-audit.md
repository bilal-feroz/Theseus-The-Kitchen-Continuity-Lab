# SDK capability audit

What OpenMinion offers for persistent agents, what this lab verified, and where the gap is. Checked on 10 December 2026 against the published packages, the official documentation and the source of the same releases.

| | |
|---|---|
| Runtime | `openminion` 0.1.24, 0.1.25, 0.1.26 and 0.1.27 from PyPI, also 0.1.19 as a starting point |
| Python | 3.11.9 |
| System | Windows 11 for everything. Linux for the tests, the repro scripts and scripted experiments, in CI. |
| Dependencies | pinned per version in [`envs/`](../envs), recorded in every `manifest.json` |
| Models | Ollama with qwen2.5:3b for live runs, a scripted policy for controlled runs |

## Interfaces the lab uses

Only public imports: `APIRuntime`, `Agent`, `tool`, plus the `openminion` command line.

| Interface | Used for | Status |
|---|---|---|
| `openminion config init` | Creating the runtime home | Verified. It stores an absolute `storage.path`, see [T-06](findings.md#t-06). |
| `APIRuntime.from_config_path(config, home_root=, data_root=)` | One runtime per home, one writer per home | Verified |
| `APIRuntime.close()` | Closing every writer before the snapshot | Verified: afterwards every database grants the write lock |
| `Agent(runtime=, instructions=, tools=, session_id=)` | The kitchen manager | Verified. Long instructions are cut, see [T-01](findings.md#t-01). |
| `Agent.run(message, thread_id=, approval_callback=, timeout_seconds=)` | Every turn | Verified. History needs `thread_id`, see [T-02](findings.md#t-02). |
| `@tool(min_scope=, idempotent=, dangerous=)` | Seven kitchen tools | Verified |
| `memory.write` as a native tool | Durable memory | Verified. Recall can fail, see [T-05](findings.md#t-05). |
| `action_policy.rules` with `auto` and `ask` | Routine work runs, discarding asks | Verified for custom tools in all versions used |
| `approval_callback` | The operator's decision, allow and deny | Verified inside one turn |
| `openminion storage verify --sqlite` | A step of the upgrade | Works for one file, see [T-07](findings.md#t-07) |
| Migration on first open | The documented cold upgrade | Verified from 0.1.19 to 0.1.25 with two schema changes |

## What is persistent, and where

The lab keeps three kinds of knowledge apart, because they can fail separately.

| | Owner | Where | How the lab checks it |
|---|---|---|---|
| Session history | OpenMinion | `state/openminion.db`: messages, events, threads | Row by row before and after, and in the first resumed model request |
| Durable memory | OpenMinion | `memory/memory.db` | The stored record, and whether it is in the request of a new session |
| Facts of the kitchen | The application | The lab's own SQLite file | The append-only ledger. The agent sees them only through tools. |

A home holds 17 SQLite databases after the first turn. All of them are snapshotted and checked.

## Not tested

| Capability | Why |
|---|---|
| Hot swap of a running agent | Not offered by OpenMinion. The upgrade happens between turns with every process stopped. |
| PostgreSQL storage | Outside the scope of this lab |
| Delegation and handoffs | The workflow needs one agent. A second one would only add noise. |
| Skills, cron, daemon, MCP, A2A | Not part of the workflow |
| Downgrades | The upgrade guide asks for a restored backup instead |
| Cortensor Portal | No access. The provider is configured in the lab but untested. |
| Gemma 4 | Not run. The live runs used qwen2.5:3b. |
| OpenAI and OpenRouter | No key. Configured but untested. |
| macOS | Not available |

## Where the documentation and the runtime differ

| Topic | Documentation | Runtime |
|---|---|---|
| Sessions | "Supply a stable ID when calls should share continuity" | A stable `session_id` starts a new thread on every `run` ([T-02](findings.md#t-02)) |
| Temperature | A provider setting, written by `config init` | Not sent to the model ([T-04](findings.md#t-04)) |
| `task_update` | Optional in the tool schema | Needed on every thread that has a current task ([T-03](findings.md#t-03)) |
| `storage verify` | Offered as a command, not mentioned in the upgrade guide | Without `--sqlite` it does not look at the home ([T-07](findings.md#t-07)) |

## What already exists, and the gap

**Migrations and the upgrade guide** bring the databases to the new schema. The guide also says where that ends: a schema migration does not certify application-level provider or tool behaviour.

**Checkpoints and replay** read recorded task state. They do not call a provider or run tools again.

**`openminion-eval`** scores traces that it is given. It does not start a runtime, upgrade it or compare two versions.

None of them answers the question a builder has on upgrade day: *will my agent, with its sessions, its memory and its half-finished work, still behave the same?* THESEUS answers it for one workflow by running it on both versions from the same snapshot. The lab is a test harness around the SDK. It contains no agent framework of its own and changes nothing inside OpenMinion.
