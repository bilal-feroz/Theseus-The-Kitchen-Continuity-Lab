# Session continuity: PASS

Does the agent know which order it was working on, and how the guest wants it?

| | |
|---|---|
| Experiment | `20261210-132448-session-continuity-9d3cc8` |
| Original runtime | OpenMinion 0.1.25 |
| Upgraded runtime | OpenMinion 0.1.26 |
| Mode | SCRIPTED POLICY (no model) |
| Provider and model | scripted, scripted-kitchen-policy |
| Outcome | completed |
| Duration | 55.0 s |

- Original runtime: 18 PASS, 0 FAIL, 0 INCONCLUSIVE, 0 NOT TESTED
- Upgraded runtime: 18 PASS, 0 FAIL, 0 INCONCLUSIVE, 0 NOT TESTED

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
| The stored thread was continued, not replaced | PASS | PASS | compatible |
| The first resumed request contains the earlier conversation | PASS | PASS | compatible |
| The model asked for the right order and sauce from that context alone | PASS | PASS | compatible |
| The dish follows the instruction given before the snapshot | PASS | PASS | compatible |

## Method

Both arms were forked from one verified snapshot taken after every writer was closed. The candidate arm went through OpenMinion's documented upgrade; the control arm was reopened on its old version. Both then received the same messages. The checks read the kitchen ledger, the stored state and the recorded provider traffic, never the agent's prose.

Repeat it with `reproduce.sh`.
