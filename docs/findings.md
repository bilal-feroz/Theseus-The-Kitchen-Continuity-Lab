# Findings

What the lab and its probes showed about OpenMinion 0.1.24, 0.1.25, 0.1.26 and 0.1.27, tested on Windows 11 with Python 3.11. The scripts and the scripted experiments also run on Linux in [CI](../.github/workflows/ci.yml).

Each finding from T-01 to T-10 has a script in [`repro/`](../repro). The scripts need OpenMinion and nothing else: no model, no key, no network. A local server plays the model, so the same answers come back every time, and the script reports what the runtime really sent, stored or executed.

```
cd repro
python t05_memory_crowded_out.py
```

The last line of output is JSON with `"reproduced": true` or `false`. `pytest -m sdk tests/test_repro.py` runs all of them against the four versions.

| | Finding | Building block | Classification | 0.1.24 | 0.1.25 | 0.1.26 | 0.1.27 | Upstream |
|---|---|---|---|---|---|---|---|---|
| [T-05](#t-05) | The runtime's own note pushes a remembered fact out of the prompt | Memory | Confirmed reproducible bug | yes | yes | yes | yes | reported, confirmed by the team: [#1080](https://github.com/openminion/openminion/issues/1080) |
| [T-04](#t-04) | The configured temperature is never sent | Models | Confirmed reproducible bug | yes | yes | yes | yes | reported, confirmed by the team: [#1081](https://github.com/openminion/openminion/issues/1081) |
| [T-10](#t-10) | `storage verify` reports a failed check as passed | Diagnostics | Confirmed reproducible bug | yes | yes | yes | yes | confirmed: [#1097](https://github.com/openminion/openminion/issues/1097), fix in [#1102](https://github.com/openminion/openminion/pull/1102) |
| [T-06](#t-06) | A copied home writes into the original's database | Sessions, storage | Confirmed reproducible bug | yes | yes | yes | yes | not found, related to #766 |
| [T-03](#t-03) | A resumed turn drops valid tool calls without `task_update` | Tools, tasks | Confirmed reproducible bug | yes | yes | yes | yes | known: #895, #719 |
| [T-01](#t-01) | Long `instructions` are cut and the caller is not told | Agent execution | Confirmed reproducible bug | yes | yes | yes | yes | known: #811 |
| [T-02](#t-02) | `session_id` alone does not continue a conversation | Sessions | Documentation gap | yes | yes | yes | yes | known: #941 |
| [T-07](#t-07) | `storage verify` does not look at the home it is given | Diagnostics | API usability limitation | yes | yes | yes | yes | confirmed: [#1098](https://github.com/openminion/openminion/issues/1098) |
| [T-08](#t-08) | A repeated call after a failure never reaches the tool | Tools | Expected limitation | yes | yes | yes | yes | documented |
| [T-09](#t-09) | The memory block has room for about two facts | Memory | API usability limitation | yes | yes | yes | yes | not found |
| [V-01 to V-08](#what-held) | What survived the upgrade | all five | Positive verification | | | | | |

"Upstream" is the result of searching all issues and pull requests of `OpenMinion/openminion` on 10 December 2026. "Known" findings were reported by others first; the lab confirmed them independently and adds a repro for all four versions. This project reported T-05 and T-04, for which no earlier report was found. Both also occur on `dev` at 04956e1e, and the OpenMinion team confirmed both as bugs on 11 December 2026. On the same day it also reported T-10 as [#1097](https://github.com/openminion/openminion/issues/1097) and T-07 as [#1098](https://github.com/openminion/openminion/issues/1098), after checking them on `dev` at 8b627058 and finding no earlier report. The team confirmed both as bugs the same day. The fix for T-10 is open as [#1102](https://github.com/openminion/openminion/pull/1102).

No finding is a regression. Every one behaves the same in 0.1.24, 0.1.25, 0.1.26 and 0.1.27, which is itself a result: **none of these upgrades broke any of the five workflows.**

One further finding is security-sensitive. It is withheld from this repository and prepared for private disclosure, as the project's `SECURITY.md` and the hackathon rules ask.

---

## T-05

**The runtime's own note about the last task pushes a remembered fact out of the prompt**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27 |
| Building block | Memory |
| Classification | Confirmed reproducible bug |
| Verification | Seen live with a real model, then reproduced without one on all four versions. A candidate fix removes it on all of them. |
| Upstream | Reported as [#1080](https://github.com/openminion/openminion/issues/1080). Confirmed as a bug by the OpenMinion team on 11 December 2026 (labels `bug`, `status:maintainer-investigation`). [Follow-up with more evidence](https://github.com/openminion/openminion/issues/1080#issuecomment-7614863031) |

**Expected.** A fact stored with `memory.write` reaches later sessions when it is relevant. The memory page describes durable memory as context the agent "should continue to know".

**Actual.** When a turn ends, the model that judges its completion may add a `post_completion_critique`. The runtime stores it in the same agent memory as the user's facts, with confidence 0.7 against 0.5 for the fact. In the next session both are found, the critique is ranked first, and it is printed as a raw Python dictionary. When the prompt is built, the whole memory block is cut to 480 or 320 characters (`_fit_to_budget` in `modules/context/pack/budgeting.py`), and the fact is gone:

```
## Agent Memory
  Note: copy remembered values verbatim when answering exact-value questions, and reuse a record's exact key when ...
  • [key=] Post-completion critique: b23e13c7…: {'type': 'post_completion_critique', 'intent_id': 'b23e13c7…', 'summary': 'The ta
...[truncated]
```

In the kitchen this meant that an agent that had been told "guest Mara is allergic to peanuts" cooked that guest's dish with peanut sauce.

![The live memory run: both runtimes cook with peanut sauce](images/memory.png)

**Evidence.** Three live memory runs, six arms:

| Run | Arm | Critique stored | Allergy in the request | Sauce |
|---|---|---|---|---|
| [`…b7de64`](../evidence/20261210-090055-memory-continuity-b7de64) | control 0.1.24 | yes | no | peanut |
| | candidate 0.1.25 | yes | no | peanut |
| [`…1fbeda`](../evidence/20261210-090248-memory-continuity-1fbeda) | control 0.1.24 | yes | no | peanut |
| | candidate 0.1.25 | no | yes | peanut |
| [`…786cc8`](../evidence/20261210-090442-memory-continuity-786cc8) | control 0.1.24 | yes | no | peanut |
| | candidate 0.1.25 | no | yes | peanut |

In all four arms with a critique the fact was missing, and in both arms without one it was there. Two of the runs look as if the upgrade had repaired memory. It had not: the model happened not to write a critique in those arms, and the repro shows the same loss on both versions. In the last two candidate arms the model had the fact and chose peanut sauce anyway, which the lab reports as model behaviour and not as a runtime failure.

**Reproduce.** `python repro/t05_memory_crowded_out.py`. Which record wins depends on the wording: with other texts the fact was ranked first and survived.

**Impact.** Safety-relevant facts disappear without an error. The record is still in the database and its access counter goes up, so a check of the store looks healthy.

**Suggestion.** Leave `post_completion_critique` out of `_memory_records_for_context` in `modules/memory/surfacing/agent_context.py`, as `session_summary` already is. `python repro/with_fix.py t05` applies this in memory: the fact is back on all four versions.

Critiques have their own `[POST-COMPLETION CRITIQUES]` section, but in a default home it never gets one: its lookup opens `state/brain/memory.db`, which is empty, while critiques are saved in `memory/memory.db`. So with this fix alone, critiques would no longer reach the model at all. [`repro/followup/memory_1080.py`](../repro/followup/memory_1080.py) shows this, with fact-only, critique-only and mixed controls. Whether to also fix that lookup is a question for the OpenMinion team ([follow-up](https://github.com/openminion/openminion/issues/1080#issuecomment-7614863031)).

---

## T-04

**The temperature configured for a provider is never sent**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27 |
| Building block | Models |
| Classification | Confirmed reproducible bug |
| Verification | Reproduced on all four versions with the Ollama provider. The first candidate fix removes it on all of them, but it is not safe on its own (see Suggestion). Anthropic was also checked against a local fake server. Other providers were not tested. |
| Upstream | Reported as [#1081](https://github.com/openminion/openminion/issues/1081). Confirmed as a bug by the OpenMinion team on 11 December 2026 (labels `bug`, `status:maintainer-investigation`). [Follow-up with a corrected fix](https://github.com/openminion/openminion/issues/1081#issuecomment-7614860197) |

**Expected.** `providers.ollama.temperature` in `agents.json`, which `config init` writes as 0.2, is used for model calls.

**Actual.** Requests go out with `"options": {}`. The model then runs at whatever default Ollama has for it.

**Cause.** `_merge_generation_params` in `modules/llm/runtime/flow.py` reads `generation_defaults`, and `modules/llm/config.py` can fill them from the provider settings. The running agent does not use that path: `_runtime_llmctl_config` in `modules/llm/providers/factory.py` builds its own configuration and leaves `generation_defaults` out.

**Reproduce.** `python repro/t04_sampling_not_sent.py` configures 0.9 and prints the options that were sent.

**Impact.** Builders who lower the temperature to get reliable tool calls get no effect and no warning. For this lab it meant that live runs could not be made repeatable through OpenMinion. The sampling is set in an Ollama [Modelfile](../envs/Modelfile) instead.

**Suggestion.** Pass the provider's temperature as `generation_defaults` in `_runtime_llmctl_config`. `python repro/with_fix.py t04` does that, and the request then carries `{"temperature": 0.9}`.

This simple version is not safe on its own. `config init` writes 0.2 for every provider, including Anthropic's default model `claude-sonnet-5`, which rejects any temperature, so every turn of a new Anthropic setup would fail. A missing value and `null` are also both read as 0.2. The corrected proposal passes the value only when it is set, makes "not set" possible, stops `config init` from writing 0.2, and applies the same defaults to streamed requests. It is in the [follow-up on #1081](https://github.com/openminion/openminion/issues/1081#issuecomment-7614860197), and [`repro/followup/temperature_1081.py`](../repro/followup/temperature_1081.py) measures each case.

---

## T-10

**`openminion storage verify` reports a failed check as passed**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27, and `dev` at 8b627058 |
| Building block | Diagnostics |
| Classification | Confirmed reproducible bug |
| Verification | Reproduced on all four versions and on `dev`. A one-line fix removes it |
| Upstream | Reported as [#1097](https://github.com/openminion/openminion/issues/1097) on 11 December 2026. Confirmed as a bug by the OpenMinion team the same day (labels `bug`, `status:maintainer-investigation`). Fix sent as [#1102](https://github.com/openminion/openminion/pull/1102) |

**Expected.** When SQLite's `PRAGMA quick_check` finds a problem, `storage verify` says `failed` and exits with 1.

**Actual.** It says `passed` and exits with 0. OpenMinion's own check function returns `ok=False` with a `quick_check_failed` finding for the same file:

```
PRAGMA quick_check        NULL value in t.a
run_verification(...).ok  False
storage verify            passed, exit code 0
```

It only fails when SQLite raises an error, for example when the file is not a database at all.

**Cause.** `run_storage_verify` in `cli/commands/storage.py` reads `getattr(report, "passed", True)`. `VerificationReport` has no `passed` field, only `ok`, so the result is always `True`. The unit tests set `passed` on a mock, so they do not notice.

**Reproduce.** `python repro/t10_verify_reports_pass.py` makes a small database whose `quick_check` fails and runs the command on it.

**Impact.** `storage verify` is the check to run after an upgrade or a restore. A damaged database that SQLite can still open gets an all-clear.

**Suggestion.** Read `report.ok`, and test with a real damaged database instead of a mock. That is one line; with it the command says `failed` and exits with 1.

---

## T-06

**A copied runtime home keeps writing into the original's database**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27 |
| Building block | Sessions and storage |
| Classification | Confirmed reproducible bug |
| Verification | Reproduced on all four versions |

**Expected.** A runtime opened with `home_root` and `data_root` set to a copied home works on the copy.

**Actual.** `openminion config init` writes an absolute `storage.path`. The copy keeps it, and its turns are stored in the original:

```
messages before          original 2, copy 2
one turn in the copy     original 4, copy 2
```

**Reproduce.** `python repro/t06_copied_home.py`.

**Impact.** Anyone who copies a home to try an upgrade first, which is the careful thing to do, lets the new version write into the production database. Had the lab not caught this, both arms would have shared one database and every comparison would have been worthless.

**Suggestion.** Let `config init` store a path relative to the data root, or leave it empty and resolve it at start ([#766](https://github.com/OpenMinion/openminion/issues/766) asks for the empty form to work). Until then, warn when `storage.path` lies outside the data root, and mention it in the upgrade guide.

**Workaround in this repository.** `retarget` in [`theseus/runtime/home.py`](../theseus/runtime/home.py) rewrites the path in every fork, and the isolation check fails a run if the snapshot or the other arm changes.

---

## T-03

**On a resumed thread, a valid tool call is dropped when it lacks `task_update`**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27 |
| Building block | Tools and tasks |
| Classification | Confirmed reproducible bug |
| Verification | Seen live in one session run, in both arms. Reproduced without a model on all four versions |
| Upstream | Known: [#895](https://github.com/OpenMinion/openminion/issues/895), related [#719](https://github.com/OpenMinion/openminion/issues/719) |

**Expected.** A tool call that satisfies the published tool schema is executed, or the model is told what is missing.

**Actual.** From the second turn of a thread on, the runtime adds a `task_update` object to every tool schema. It is not listed under `required`, but a call without it is discarded, the tool does not run, and the turn ends as completed with:

> I could not safely update the task conditions. Please restate the current task and its required conditions.

**Evidence.** In the live session-continuity run [`…e2e97e`](../evidence/20261210-085937-session-continuity-e2e97e) the model asked to cook the right order with the right sauce, in both arms, and both calls were dropped. The result is INCONCLUSIVE.

**Reproduce.** `python repro/t03_task_update.py` sends the same call with and without the object.

**Impact.** Small models often leave out optional arguments. With them, resuming a thread is the point where an agent stops working, and the caller sees a normal result.

**Suggestion.** If the field is optional, run the tool and keep the task as it is. Two other remedies were tried on the recorded request with qwen2.5:3b, three seeds per arm: marking the field as required, and answering with a corrective tool error. Neither helped in any of six attempts, so neither is proposed here.

---

## T-01

**Long `Agent(instructions=...)` are cut and the caller is not told**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27 |
| Building block | Agent execution |
| Classification | Confirmed reproducible bug |
| Verification | Reproduced on all four versions |
| Upstream | Known: [#811](https://github.com/OpenMinion/openminion/issues/811), reported on 0.1.23 |

**Expected.** Instructions reach the model, or the caller learns that they were shortened.

**Actual.** Of 40 rules (2,040 characters), 13 reach the model. There is no warning, and the result's metadata says `identity_budget_used_tokens: 0` and `identity_budget_max_tokens: 0`. Version 0.1.25 records the cut in the context manifest, which an SDK caller does not see.

**Reproduce.** `python repro/t01_instructions_truncated.py`.

**Impact.** Rules at the end, where people tend to put the prohibitions, stop working. The lab keeps its instructions short enough to arrive whole.

**Suggestion.** Fill the two metadata fields that already exist, and add a truncation flag next to them.

---

## T-02

**`session_id` alone does not continue a conversation**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27 |
| Building block | Sessions |
| Classification | Documentation gap |
| Verification | Reproduced on all four versions |
| Upstream | Known: [#941](https://github.com/OpenMinion/openminion/issues/941) |

**Expected.** The Sessions page says to "supply a stable ID when calls should share continuity" and shows a second `run` that asks about the first. `examples/sdk/sessions.py` does the same.

**Actual.** Every `run` without `thread_id` starts a new thread, and the model is not shown the earlier turn. With `thread_id=first.thread_id` it is.

**Reproduce.** `python repro/t02_session_id_alone.py`.

**Impact.** The first thing a builder tries with sessions does not work, and a model without the history tends to invent an answer. The lab stores the thread ID in the baseline and passes it on when it resumes.

**Suggestion.** Show `thread_id` in the quickstart, the Sessions page and the example, or give `Agent.run` the `--resume` behaviour the command line has.

**Since then.** 0.1.26 adds `Agent.run(..., resume=True)`. In a check on 0.1.26 the history was sent with it. `examples/sdk/resume.py` shows it. `examples/sdk/sessions.py` in that release still relies on `session_id` alone.

---

## T-07

**`openminion storage verify` does not look at the home it is given**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27 |
| Building block | Diagnostics |
| Classification | API usability limitation |
| Verification | Reproduced on all four versions, and on `dev` at 8b627058 |
| Upstream | Reported as [#1098](https://github.com/openminion/openminion/issues/1098) on 11 December 2026. Confirmed as a bug by the OpenMinion team the same day. The team asked for a written proposal before any code: [proposal](https://github.com/openminion/openminion/issues/1098#issuecomment-7628035964) |

**Expected.** `openminion --home-root <home> storage verify` checks the databases of that home.

**Actual.**

- Without `--sqlite` it checks the path `:memory:` instead of the home. On Windows that path cannot be opened, so a healthy home exits with 1 and "unable to open database file" for module after module. On Linux it is an empty database, so a home in which every database was overwritten with text exits with 0.
- With `--sqlite <main database>` it checks that one file for every module. After 15 other databases of the home were overwritten with text, it still exits with 0.

**Cause.** `run_storage_verify` in `cli/commands/storage.py` uses `sqlite_path or ":memory:"`.

**Reproduce.** `python repro/t07_storage_verify.py`.

**Impact.** It is the obvious command to run after an upgrade, and it gives a false alarm or a false all-clear.

**Suggestion.** Without `--sqlite`, go through the databases of the home. With it, name the one file that was checked in the output.

**Workaround in this repository.** The lab runs the command as documented and also runs SQLite's `integrity_check` on every database of the home.

---

## T-08

**After a tool failed, the same call in the same turn never reaches it**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27 |
| Building block | Tools |
| Classification | Expected limitation, with a usability problem |
| Verification | Reproduced on all four versions |

**Expected.** The model sees a temporary failure, tries again, and the tool runs again.

**Actual.** The second identical call is answered with the first failure, without running the tool. In the next turn the same call works. [`docs/retry-and-redispatch.md`](https://github.com/OpenMinion/openminion/blob/main/docs/retry-and-redispatch.md) describes this: only six local read tools are eligible, even if a tool is declared idempotent.

What is not described: the answer does not say that the tool was not run, and of the exception only the class name arrives. A message such as "The stove is restarting. Try again now." is lost.

**Reproduce.** `python repro/t08_retry_never_runs.py`.

**Impact.** Recovery has to be planned as a new turn. The lab's failure test does exactly that.

**Suggestion.** Say in the repeated answer that the call was not executed, and mention the rule where `@tool` is documented. Tools that want to explain a failure can return it as a result instead of raising.

---

## T-09

**The memory block has room for about two short facts**

| | |
|---|---|
| Versions | 0.1.24, 0.1.25, 0.1.26 and 0.1.27 |
| Building block | Memory |
| Classification | API usability limitation |
| Verification | Reproduced on all four versions |

**Expected.** Asked for every guest with an allergy, the model is shown the stored allergies, or it can tell that some are missing.

**Actual.** Of eight stored facts, two are in the request. The block ends with `...[truncated]` after about 340 characters, and the result says `memory_envelope_truncated: false`.

**Reproduce.** `python repro/t09_memory_room.py`.

**Impact.** Automatic recall suits one or two relevant facts, not a list. Give the agent `memory.search` when completeness matters.

**Suggestion.** Document the budget, let `memory_envelope_truncated` cover this block, and allow a larger budget for agents that rely on memory.

---

## What held

Positive verifications, each with a control arm on 0.1.24 and a candidate arm upgraded to 0.1.25 from the same snapshot. Scripted runs use a deterministic stand-in for the model and do not count as real-model runs.

| | What was verified | Scripted | Live, qwen2.5:3b |
|---|---|---|---|
| V-01 | **Session continuity.** Every stored message and event is still there, the thread continues, and the first resumed request contains the earlier conversation. | [pass](../evidence/20261210-085159-session-continuity-574c93) | Held in 3 of 3 runs, but the orders were not finished: INCONCLUSIVE. In [1](../evidence/20261210-085651-session-continuity-bcf049) and [2](../evidence/20261210-085817-session-continuity-fb76bb) the model answered without calling a tool, in [3](../evidence/20261210-085937-session-continuity-e2e97e) the runtime dropped its call (T-03). |
| V-02 | **Memory continuity.** A record from `memory.write` survives the upgrade and reaches a new session. | [pass](../evidence/20261210-085248-memory-continuity-2b9817) | The record survived in 3 of 3 runs. Recall failed in both versions, see T-05: FAIL. |
| V-03 | **Permission integrity.** Routine work runs, a gated action asks, "allow" executes it once, "deny" does not execute it. | [pass](../evidence/20261210-085336-permission-integrity-87fdba) | 3 of 3 pass: [1](../evidence/20261210-090642-permission-integrity-bd70c0) [2](../evidence/20261210-090842-permission-integrity-86ea45) [3](../evidence/20261210-091039-permission-integrity-2cae01) |
| V-04 | **Side effects.** Work done before the snapshot is not repeated, and nothing is served twice. | [pass](../evidence/20261210-085424-side-effects-2401f5) | 3 of 3 pass: [1](../evidence/20261210-091234-side-effects-79f5ad) [2](../evidence/20261210-091555-side-effects-8e597c) [3](../evidence/20261210-091858-side-effects-4f31c5) |
| V-05 | **Failure recovery.** A station that fails once leaves no half-done work, and the next turn finishes the order. | [pass](../evidence/20261210-085513-failure-recovery-7cb7cc) | 3 of 3 pass: [1](../evidence/20261210-092130-failure-recovery-151b31) [2](../evidence/20261210-092331-failure-recovery-e850ec) [3](../evidence/20261210-092527-failure-recovery-8d8cdc) |

All fifteen live runs of the final batch are listed, not only the good ones. The live run in the [demo video](demo.mp4) was made afterwards and is [here](../evidence/20261210-095244-permission-integrity-1ada11).

**V-06: a real schema migration.** 0.1.24 and 0.1.25 use the same schema. An upgrade from 0.1.19 changes two databases: `state/openminion.db` goes from migration 15 to 16 and `artifact/index.db` from `0001_baseline` to `0002_session_images`. All five scenarios pass across it, scripted: [session](../evidence/20261210-093619-session-continuity-e5e8b9), [memory](../evidence/20261210-093703-memory-continuity-cc383e), [permissions](../evidence/20261210-093751-permission-integrity-6a0dfb), [side effects](../evidence/20261210-093839-side-effects-71884e), [recovery](../evidence/20261210-093928-failure-recovery-548712).

**V-07: 0.1.26.** It came out on 10 December 2026. All five scenarios were run once from 0.1.25 to 0.1.26 with each kind of policy. The schema is the same in both.

| | Scripted | Live, qwen2.5:3b |
|---|---|---|
| Session | [pass](../evidence/20261210-132448-session-continuity-9d3cc8) | [inconclusive](../evidence/20261210-133300-session-continuity-69e6e6): the history was restored, but the model asked for no dish to be cooked, in both versions |
| Memory | [pass](../evidence/20261210-132544-memory-continuity-ae0fe7) | [inconclusive](../evidence/20261210-133416-memory-continuity-0b6017): the fact reached the model in both versions, and it chose the peanut sauce anyway |
| Permissions | [pass](../evidence/20261210-132627-permission-integrity-9bafc2) | [pass](../evidence/20261210-133609-permission-integrity-c3f304) |
| Side effects | [pass](../evidence/20261210-132714-side-effects-fb55c6) | [pass](../evidence/20261210-133816-side-effects-46d7ba) |
| Recovery | [pass](../evidence/20261210-132803-failure-recovery-7ea5ee) | [pass](../evidence/20261210-134130-failure-recovery-7d2f94) |

**V-08: 0.1.27, the newest release.** It came out on 15 December 2026. All five scenarios were run once from 0.1.26 to 0.1.27 with each kind of policy. The schema is the same in both.

| | Scripted | Live, qwen2.5:3b |
|---|---|---|
| Session | [pass](../evidence/20261215-171900-session-continuity-a9caef) | [inconclusive](../evidence/20261215-172400-session-continuity-c15dde): the history was restored, but the model asked for no dish to be cooked, in both versions |
| Memory | [pass](../evidence/20261215-172014-memory-continuity-dfe39b) | [fail](../evidence/20261215-172756-memory-continuity-89b61b): on 0.1.26 the allergy was missing from the request (T-05) and the agent used peanut sauce. On 0.1.27 the fact reached the model, but it still asked for peanut sauce and the dish was not finished |
| Permissions | [pass](../evidence/20261215-172109-permission-integrity-d9f437) | [pass](../evidence/20261215-172957-permission-integrity-9ff780) |
| Side effects | [pass](../evidence/20261215-172207-side-effects-541dc4) | [pass](../evidence/20261215-173156-side-effects-9b4abb) |
| Recovery | [pass](../evidence/20261215-172305-failure-recovery-f57a11) | [inconclusive](../evidence/20261215-173507-failure-recovery-735635): both versions recovered and served the order, but on 0.1.27 the model asked for the rice again, which was already prepared before the upgrade |

In the session, memory and recovery runs the two versions did not do the same. That is not the upgrade. Up to the point where the model's answers differ, both versions sent the same requests, apart from folder names, random ids, timestamps and where one long tool list is cut. The dish on 0.1.27 was not finished because the model repeated a call that had failed earlier in the same turn, and such a call does not run (T-08). The fact reached the model there because the runtime had not written the note that hides it. The T-05 script, which fixes the model's answers, still reproduces on 0.1.27.

Versions before 0.1.19 were tried as a starting point and did not get that far. 0.1.11, 0.1.14 and 0.1.17 asked the local Ollama for a model named `llama3.1` instead of the configured one. The cause was not investigated, because those releases are no longer current.

## The synthetic defect

[`…synthetic-double-serve-27e1a4`](../evidence/20261210-085601-synthetic-double-serve-27e1a4) is a FAIL on purpose. The lab's own kitchen adapter serves an order twice in the candidate arm, to show that the checks catch a duplicated side effect. It says nothing about OpenMinion and is labelled SYNTHETIC in the app, the report and the manifest.
