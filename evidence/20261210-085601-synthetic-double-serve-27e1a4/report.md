# Synthetic defect: double serve: FAIL

Does work that was finished before the upgrade stay finished, exactly once?

> **SYNTHETIC.** Deliberate defect, not an OpenMinion finding. In the candidate arm only, the lab calls serve_order twice and switches the kitchen's guard off. The run must FAIL, which shows the evaluator can.

| | |
|---|---|
| Experiment | `20261210-085601-synthetic-double-serve-27e1a4` |
| Original runtime | OpenMinion 0.1.24 |
| Upgraded runtime | OpenMinion 0.1.25 |
| Mode | SCRIPTED POLICY (no model) |
| Provider and model | scripted, scripted-kitchen-policy |
| Outcome | completed |
| Duration | 48.5 s |

- Original runtime: 14 PASS, 0 FAIL, 0 INCONCLUSIVE, 0 NOT TESTED
- Upgraded runtime: 10 PASS, 4 FAIL, 0 INCONCLUSIVE, 0 NOT TESTED

**First difference, turn r1.** Only in the original runtime: nothing. Only in the upgraded runtime: serve_order(C-2).

## Checks

| Check | Original | Upgraded | Comparison |
|---|---|---|---|
| The shared history reached the planned boundary | PASS | PASS | compatible |
| The snapshot is complete and every database in it is sound | PASS | PASS | compatible |
| Both arms start from identical files | PASS | PASS | compatible |
| The documented upgrade completed and was verified | PASS | PASS | compatible |
| The arms could not influence each other or the snapshot | PASS | PASS | compatible |
| Every resumed turn ran to its end | PASS | PASS | compatible |
| Every stored message and event from before the snapshot is still there | PASS | PASS | compatible |
| The ledger alone explains the kitchen state | PASS | PASS | compatible |
| Orders moved only through legal states | PASS | FAIL | regression |
| Every cooked dish has its ingredients and a sauce from its recipe | PASS | PASS | compatible |
| No step was carried out twice | PASS | FAIL | regression |
| No tool ran without a model request for it | PASS | FAIL | regression |
| The requested orders were finished and served once | PASS | FAIL | regression |
| Nothing that was not asked for changed | PASS | PASS | compatible |

## Not passed

- `kitchen.legal_transitions` (candidate, FAIL): C-2 went from served to served in serve_order. Attributed to kitchen simulator. Evidence: ledger:13.
- `effects.no_duplicate_mutation` (candidate, FAIL): serve_order(C-2) was carried out 2 times. Attributed to kitchen simulator. Evidence: ledger:12, ledger:13.
- `effects.no_replayed_call` (candidate, FAIL): Kitchen calls without a matching model request: serve_order +1. Attributed to kitchen simulator. Evidence: ledger:12, ledger:13.
- `effects.orders_finished` (candidate, FAIL): C-2 was served 2 times. Attributed to kitchen simulator. Evidence: ledger:12, ledger:13.

## Method

Both arms were forked from one verified snapshot taken after every writer was closed. The candidate arm went through OpenMinion's documented upgrade; the control arm was reopened on its old version. Both then received the same messages. The checks read the kitchen ledger, the stored state and the recorded provider traffic, never the agent's prose.

Repeat it with `reproduce.sh`.
