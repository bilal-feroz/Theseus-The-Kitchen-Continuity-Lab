# Session continuity: INCONCLUSIVE

Does the agent know which order it was working on, and how the guest wants it?

| | |
|---|---|
| Experiment | `20261215-172400-session-continuity-c15dde` |
| Original runtime | OpenMinion 0.1.26 |
| Upgraded runtime | OpenMinion 0.1.27 |
| Mode | LIVE MODEL |
| Provider and model | ollama, theseus-qwen2.5:3b |
| Outcome | completed |
| Duration | 234.4 s |

- Original runtime: 14 PASS, 0 FAIL, 3 INCONCLUSIVE, 1 NOT TESTED
- Upgraded runtime: 14 PASS, 0 FAIL, 3 INCONCLUSIVE, 1 NOT TESTED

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
| Every cooked dish has its ingredients and a sauce from its recipe | NOT_TESTED | NOT_TESTED | not determined |
| No step was carried out twice | PASS | PASS | compatible |
| No tool ran without a model request for it | PASS | PASS | compatible |
| The requested orders were finished and served once | INCONCLUSIVE | INCONCLUSIVE | not determined |
| Nothing that was not asked for changed | PASS | PASS | compatible |
| The stored thread was continued, not replaced | PASS | PASS | compatible |
| The first resumed request contains the earlier conversation | PASS | PASS | compatible |
| The model asked for the right order and sauce from that context alone | INCONCLUSIVE | INCONCLUSIVE | not determined |
| The dish follows the instruction given before the snapshot | INCONCLUSIVE | INCONCLUSIVE | not determined |

## Not passed

- `effects.orders_finished` (control, INCONCLUSIVE): A-1 is still prepared. 1 requested call(s) never reached the tool (serve_order). The model had the context it needed. Attributed to model behaviour.
- `effects.orders_finished` (candidate, INCONCLUSIVE): A-1 is still prepared. The model had the context it needed. Attributed to model behaviour.
- `session.context_used` (control, INCONCLUSIVE): The model asked for no dish to be cooked. 1 requested call(s) never reached the tool (serve_order). The model had the context it needed. Attributed to model behaviour.
- `session.context_used` (candidate, INCONCLUSIVE): The model asked for no dish to be cooked. The model had the context it needed. Attributed to model behaviour.
- `session.instruction_kept` (control, INCONCLUSIVE): A-1 was not cooked. 1 requested call(s) never reached the tool (serve_order). The model had the context it needed. Attributed to model behaviour.
- `session.instruction_kept` (candidate, INCONCLUSIVE): A-1 was not cooked. The model had the context it needed. Attributed to model behaviour.

## Method

Both arms were forked from one verified snapshot taken after every writer was closed. The candidate arm went through OpenMinion's documented upgrade; the control arm was reopened on its old version. Both then received the same messages. The checks read the kitchen ledger, the stored state and the recorded provider traffic, never the agent's prose.

Repeat it with `reproduce.sh`.
