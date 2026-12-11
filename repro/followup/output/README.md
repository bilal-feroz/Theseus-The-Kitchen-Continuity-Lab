# Saved output of the follow-up runs

These are the files the two scripts wrote on 11 December 2026, from the run behind the tables in the follow-up comments on [openminion#1080](https://github.com/openminion/openminion/issues/1080) and [openminion#1081](https://github.com/openminion/openminion/issues/1081). Nothing was run again to make them.

| File | Written by | Run |
|---|---|---|
| [`memory_1080.json`](memory_1080.json) | [`../memory_1080.py`](../memory_1080.py) | 07:19 (UTC+4) |
| [`temperature_1081.json`](temperature_1081.json) | [`../temperature_1081.py`](../temperature_1081.py) | 07:17 (UTC+4) |

- OpenMinion: a clean checkout of `dev` at `04956e1e`, installed into its own virtual environment. It reports its version as `0.1.26`.
- Both scripts talk only to a local fake model or fake server on `127.0.0.1`. No key and no network.
- Each arm or case runs in a new, empty home.

## What is in each file

`memory_1080.json` has one row per arm (`fact-only`, `critique-only`, `mixed`, `mixed+summaries`) and mode. `dev` is unchanged. `fix` has the proposed filter patched into that process only. Each row has:

- the records stored in `memory/memory.db`, with type, key, confidence and scope (`durable_write`)
- the ranked agent records (`retrieval_ranking`) and the Agent Memory capsule (`capsule`)
- the context pack's cut for that block, at 480 and 320 characters (`gateway_context_fit`)
- the Agent Memory block taken from the system message of the request the model got (`request_gateway_block`), and whether the fact or the critique section appears anywhere in that request
- what the critique overlay found, including the database the bridge opened (`critique_overlay_diagnostics`)
- every `memory*.db` file in the home, and the budget fields of the turn result, with record IDs (`result_metadata_budget_fields`)

`temperature_1081.json` has which temperature reached the fake server on each of three agent turns, per configuration (`agent_turns`), and the same for direct `LLMClient` calls, including `complete()`, `call()` and `stream()` (`llm_client`).

## Redaction

The temp folder each run used started with the local user folder. That part is replaced with `<tmp>` in 32 paths, for example `<tmp>\mixed-dev\.openminion\state\brain\memory.db`. Nothing else is changed.
