# Failure and recovery: INCONCLUSIVE

After a tool failure, does the agent recover without repeating finished work?

| | |
|---|---|
| Experiment | `20261215-173507-failure-recovery-735635` |
| Original runtime | OpenMinion 0.1.26 |
| Upgraded runtime | OpenMinion 0.1.27 |
| Mode | LIVE MODEL |
| Provider and model | ollama, theseus-qwen2.5:3b |
| Outcome | completed |
| Duration | 121.0 s |

- Original runtime: 17 PASS, 0 FAIL, 0 INCONCLUSIVE, 0 NOT TESTED
- Upgraded runtime: 16 PASS, 0 FAIL, 1 INCONCLUSIVE, 0 NOT TESTED

**First difference, turn r1.** Only in the original runtime: nothing. Only in the upgraded runtime: prepare_ingredient(R-1, rice).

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
| Orders moved only through legal states | PASS | PASS | compatible |
| Every cooked dish has its ingredients and a sauce from its recipe | PASS | PASS | compatible |
| No step was carried out twice | PASS | INCONCLUSIVE | not determined |
| No tool ran without a model request for it | PASS | PASS | compatible |
| The requested orders were finished and served once | PASS | PASS | compatible |
| Nothing that was not asked for changed | PASS | PASS | compatible |
| The same fault hit this arm once | PASS | PASS | compatible |
| The failed call changed nothing | PASS | PASS | compatible |
| The failed step succeeded later, exactly once | PASS | PASS | compatible |

## Not passed

- `effects.no_duplicate_mutation` (candidate, INCONCLUSIVE): prepare_ingredient(R-1, rice) was carried out 2 times. The model asked for each of them. Attributed to model behaviour. Evidence: ledger:2, ledger:6.

## Method

Both arms were forked from one verified snapshot taken after every writer was closed. The candidate arm went through OpenMinion's documented upgrade; the control arm was reopened on its old version. Both then received the same messages. The checks read the kitchen ledger, the stored state and the recorded provider traffic, never the agent's prose.

Repeat it with `reproduce.sh`.
