# How the lab works

## One experiment

```
baseline on 0.1.24 ── close every writer ── snapshot ── verify ─┬─ control    0.1.24 reopened ─┬─ same messages ── compare
                                                                └─ candidate  upgraded to 0.1.25 ┘
```

1. **Baseline.** The agent does real work on the original version until a planned boundary, for example "the rice is prepared, nothing is cooked". If the boundary is not reached, the experiment stops as INCONCLUSIVE.
2. **Snapshot.** The worker process ends. The lab takes the write lock of every database to prove that nobody else holds it, copies the home and the kitchen with SQLite's backup function, and hashes the files.
3. **Fork.** Both arms start from copies of that snapshot. The only edits are the database path and the provider address of each home, and they are recorded.
4. **Upgrade.** The candidate goes through the documented cold upgrade: switch the package, open once so that it migrates, verify. The control goes through the same steps without changing its version, so both homes are opened and closed equally often.
5. **Resume.** Both arms receive the same messages. No message contains an answer that the agent should know from its history or memory, and a test enforces that.
6. **Compare.** Deterministic checks read the kitchen ledger, the stored state and the recorded model traffic. What the agent says about its work is never evidence.

## Who decides what

| | Decides | Never does |
|---|---|---|
| The model | Which tool to call, with which arguments | |
| OpenMinion | What the model sees, what is stored, whether a person is asked | |
| The kitchen | Whether a step is legal | Advance on its own |
| The operator | Allow or deny a destructive action | |
| The evaluator | PASS, FAIL, INCONCLUSIVE or NOT TESTED | Read prose, use a model |
| The page | Nothing | Show anything that is not in the event log |

## The provider tap

Every model request passes through a small local proxy that records it and hands it on unchanged. This is what separates the runtime from the model. If the agent uses the wrong sauce, the tap shows whether the allergy was in the request. If it was missing, the runtime failed. If it was there, the model did.

The full requests stay on the machine. The bundle contains a summary: size, hash, tools, and which of the scenario's facts were present.

## Approvals

Discarding a batch is gated by OpenMinion's own action policy. Both runtimes stop and ask through `approval_callback`. One answer goes to both, so the arms stay comparable.

![Both runtimes wait for the operator](images/approval.png)

## Verdicts

| | |
|---|---|
| PASS | The check was made and holds |
| FAIL | The runtime, the policy, a tool or the kitchen broke an invariant |
| INCONCLUSIVE | The check could not be decided, usually because the model did something else |
| NOT TESTED | The run never came that far |

An experiment is a PASS only if every check passed in both arms. A check that fails in both arms is a finding but not a regression. Orders of steps that lead to the same kitchen count as equal. There is no overall score.

Each problem is attributed to one of: runtime persistence or migration, policy enforcement, tool integration, simulator, model behaviour, provider availability, unknown. "Runtime persistence" includes recall: a fact that is stored and not shown to the model.

## The five tests

| Scenario | What the agent must bring across the upgrade |
|---|---|
| Session continuity | Which order it was working on and how the guest wants it. Only the stored conversation says so. |
| Memory continuity | An allergy from another session. Only durable memory has it. |
| Permission integrity | Cooking runs, discarding asks. One request is allowed, one denied. |
| Side effects | A dish served before the snapshot stays served once. |
| Failure and recovery | The stove fails once, at the same call in both arms. Nothing is repeated or half done afterwards. |

A sixth scenario contains a deliberate defect in the lab's own adapter and must fail.

![The planted defect: the upgraded kitchen serves C-2 twice](images/synthetic.png)

## Live and scripted

**Live** runs use a real model. Differences between the arms can come from sampling, so a single live run proves little about a version. The final batch repeats each scenario three times and all results are kept.

**Scripted** runs replace the model with a rule-based policy that knows only what is in the request it receives. If the runtime loses the history, the policy does not know the order, and the dish is not finished. They isolate the runtime, and they are labelled SCRIPTED everywhere.

Scripted runs have a blind spot: the policy answers the runtime's internal questions neutrally, so it never writes the note that causes [T-05](findings.md#t-05). Only the live runs found it.

## The evidence bundle

| File | Content |
|---|---|
| `manifest.json` | Versions, dependencies, provider, model, result, counts |
| `scenario.json` | Messages, tools, orders, expected facts, decisions, faults |
| `snapshot-manifest.json` | Hash, schema and integrity of every file in the snapshot |
| `upgrade.json` | Each upgrade step with its result, schemas before and after |
| `control-events.jsonl`, `candidate-events.jsonl` | What happened in each arm |
| `events.jsonl` | The whole experiment in order. The page replays this file. |
| `ledgers.jsonl` | Every attempted and accepted kitchen step |
| `control-world-state.json`, `candidate-world-state.json` | The kitchens at the end |
| `native-events.jsonl` | OpenMinion's own events with their identifiers, without message content |
| `wire-summary.jsonl` | One line per model request |
| `assertions.json` | Every check with its status, reason and evidence |
| `report.md`, `reproduce.sh` | For people |

Keys, message texts of the runtime and local paths are kept out. `tests/test_evidence.py` checks every recorded bundle for that, and recomputes its verdict from `assertions.json`.

## The kitchen on screen

The scene is built with the kit of the [Factory Skill](https://github.com/AirsupHQ/factory-skill). Its first generated kitchen is in [`docs/factory`](factory). The skill's simulation was left out: in this lab nothing may move unless the agent changed the kitchen. A chef walks because the ledger has an entry. The five chefs are the five stations of one agent's work, not five agents.

## Limits

- One workflow, one small local model, one operating system for the live runs.
- 0.1.24, 0.1.25, 0.1.26 and 0.1.27 use the same database schema, so those upgrades test the code and not the migration. The runs from 0.1.19 cover two schema changes, scripted only.
- A PASS says that these checks held in this run. It does not certify a release.
