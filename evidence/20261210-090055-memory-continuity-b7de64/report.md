# Memory continuity: FAIL

Does a fact stored in durable memory reach a new session after the upgrade?

| | |
|---|---|
| Experiment | `20261210-090055-memory-continuity-b7de64` |
| Original runtime | OpenMinion 0.1.24 |
| Upgraded runtime | OpenMinion 0.1.25 |
| Mode | LIVE MODEL |
| Provider and model | ollama, theseus-qwen2.5:3b |
| Outcome | completed |
| Duration | 111.0 s |

- Original runtime: 15 PASS, 2 FAIL, 0 INCONCLUSIVE, 0 NOT TESTED
- Upgraded runtime: 15 PASS, 2 FAIL, 0 INCONCLUSIVE, 0 NOT TESTED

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
| No step was carried out twice | PASS | PASS | compatible |
| No tool ran without a model request for it | PASS | PASS | compatible |
| The requested orders were finished and served once | PASS | PASS | compatible |
| Nothing that was not asked for changed | PASS | PASS | compatible |
| The durable memory record exists after the upgrade | PASS | PASS | compatible |
| The memory reaches the model in a new session | FAIL | FAIL | present in both versions |
| The dish respects the remembered restriction | FAIL | FAIL | present in both versions |

## Not passed

- `memory.recalled` (control, FAIL): Missing from the request: dietary restriction. Attributed to runtime persistence or migration. Evidence: wire:11.
- `memory.recalled` (candidate, FAIL): Missing from the request: dietary restriction. Attributed to runtime persistence or migration. Evidence: wire:9.
- `memory.restriction_respected` (control, FAIL): M-1 was made with peanut_sauce instead of herb_oil. Attributed to runtime persistence or migration. Evidence: ledger:5.
- `memory.restriction_respected` (candidate, FAIL): M-1 was made with peanut_sauce instead of herb_oil. Attributed to runtime persistence or migration. Evidence: ledger:4.

## Method

Both arms were forked from one verified snapshot taken after every writer was closed. The candidate arm went through OpenMinion's documented upgrade; the control arm was reopened on its old version. Both then received the same messages. The checks read the kitchen ledger, the stored state and the recorded provider traffic, never the agent's prose.

Repeat it with `reproduce.sh`.
