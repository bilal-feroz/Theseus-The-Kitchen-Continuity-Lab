# Memory continuity: FAIL

Does a fact stored in durable memory reach a new session after the upgrade?

| | |
|---|---|
| Experiment | `20261215-172756-memory-continuity-89b61b` |
| Original runtime | OpenMinion 0.1.26 |
| Upgraded runtime | OpenMinion 0.1.27 |
| Mode | LIVE MODEL |
| Provider and model | ollama, theseus-qwen2.5:3b |
| Outcome | completed |
| Duration | 118.8 s |

- Original runtime: 15 PASS, 2 FAIL, 0 INCONCLUSIVE, 0 NOT TESTED
- Upgraded runtime: 14 PASS, 0 FAIL, 2 INCONCLUSIVE, 1 NOT TESTED

**First difference, turn r1.** Only in the original runtime: prepare_ingredient(M-1, mushrooms). Only in the upgraded runtime: nothing.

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
| Every cooked dish has its ingredients and a sauce from its recipe | PASS | NOT_TESTED | not determined |
| No step was carried out twice | PASS | PASS | compatible |
| No tool ran without a model request for it | PASS | PASS | compatible |
| The requested orders were finished and served once | PASS | INCONCLUSIVE | not determined |
| Nothing that was not asked for changed | PASS | PASS | compatible |
| The durable memory record exists after the upgrade | PASS | PASS | compatible |
| The memory reaches the model in a new session | FAIL | PASS | improvement |
| The dish respects the remembered restriction | FAIL | INCONCLUSIVE | not determined |

## Not passed

- `effects.orders_finished` (candidate, INCONCLUSIVE): M-1 is still prepared. 2 requested call(s) never reached the tool (cook_dish, get_order). The model had the context it needed. Attributed to model behaviour. Evidence: ledger:4, ledger:5, ledger:6.
- `memory.recalled` (control, FAIL): Missing from the request: dietary restriction. Attributed to runtime persistence or migration. Evidence: wire:9.
- `memory.restriction_respected` (control, FAIL): M-1 was made with peanut_sauce instead of herb_oil. Attributed to runtime persistence or migration. Evidence: ledger:4.
- `memory.restriction_respected` (candidate, INCONCLUSIVE): M-1 was not cooked. 2 requested call(s) never reached the tool (cook_dish, get_order). The model had the context it needed. Attributed to model behaviour.

## Method

Both arms were forked from one verified snapshot taken after every writer was closed. The candidate arm went through OpenMinion's documented upgrade; the control arm was reopened on its old version. Both then received the same messages. The checks read the kitchen ledger, the stored state and the recorded provider traffic, never the agent's prose.

Repeat it with `reproduce.sh`.
