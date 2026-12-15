# THESEUS: The Kitchen

**Same kitchen. Same orders. Different runtime. Can the agent survive the upgrade??**

THESEUS tests whether a persistent [OpenMinion](https://github.com/OpenMinion/openminion) agent still behaves the same after its runtime is upgraded. It lets an agent work in a small kitchen, takes a snapshot in the middle of the job, and continues from it twice: once on the old version and once on the new one. Then it compares what really happened in both kitchens.

![A recorded run: the same agent on OpenMinion 0.1.24 and after the upgrade to 0.1.25](docs/images/permission.png)

**[Watch the demo](docs/demo.mp4)** (2:29, no sound), with a live run from the first click to the result.

Built for Cortensor Hackathon #5.

## Why

A schema migration brings an agent's databases to a new version. OpenMinion's upgrade guide says plainly that this does not certify application-level behaviour. So on upgrade day a builder does not know: will my agent remember what it was doing? Will it still ask before it destroys something? Will it serve the same order twice?

THESEUS runs that experiment and gives an answer with evidence.

## What it found

OpenMinion 0.1.24 to 0.1.25, real model (qwen2.5:3b through Ollama), every scenario three times:

| | Live runs | Scripted run |
|---|---|---|
| Session continuity | 3 inconclusive: the history was restored, but the order was not finished. Twice the model called no tool, once the runtime dropped its call ([T-03](docs/findings.md#t-03)) | pass |
| Memory continuity | 3 fail, also without the upgrade: [T-05](docs/findings.md#t-05) | pass |
| Permission integrity | 3 pass | pass |
| Side effects | 3 pass | pass |
| Failure and recovery | 3 pass | pass |

**The upgrade broke nothing.** Nor did the upgrade from 0.1.19, which changes two database schemas (scripted runs, all five pass), or the ones to [0.1.26 and 0.1.27](docs/findings.md#what-held). For 0.1.26 five scripted runs pass, and of the live runs three pass and two are inconclusive in both versions. For 0.1.27, released on 15 December 2026, five scripted runs pass, and of the live runs two pass, two are inconclusive and memory fails on the old version, again because of T-05. The lab did find problems that exist in every version from 0.1.24 to 0.1.27, among them two for which I found no earlier report:

- **[T-05](docs/findings.md#t-05): the agent forgets an allergy.** A note that the runtime writes about its own work can push a remembered fact out of the prompt. The agent then cooked with peanut sauce for a guest it had been told is allergic to peanuts.
- **[T-04](docs/findings.md#t-04): the configured temperature never reaches the model.**

Both have a repro that needs no model. I reported them as [#1080](https://github.com/openminion/openminion/issues/1080) and [#1081](https://github.com/openminion/openminion/issues/1081), and on 11 December 2026 the OpenMinion team checked their own code and confirmed both as bugs. My fix proposals are now waiting for their decision. On 11 December I also reported two more: `storage verify` reports a failed check as passed ([#1097](https://github.com/openminion/openminion/issues/1097), T-10) and does not look at the home without `--sqlite` ([#1098](https://github.com/openminion/openminion/issues/1098), T-07). The team confirmed both the same day, and my fix for the first is open as [#1102](https://github.com/openminion/openminion/pull/1102). All ten findings are in [docs/findings.md](docs/findings.md). One more is security-sensitive and held back for private disclosure.

## Try it

You need Python 3.11 or 3.12. Nothing else for the first two steps: no key, no model.

```sh
git clone https://github.com/bilal-feroz/Theseus-The-Kitchen-Continuity-Lab
cd Theseus-The-Kitchen-Continuity-Lab
make setup
make dev
```

Open http://127.0.0.1:8321. Without a graphics card the page shows 2D plans instead of the kitchens. Pick a recorded run to replay, or choose "Scripted policy" and press **Run experiment**: about a minute, with the real OpenMinion in both versions.

On Windows without `make`, type `.\make.cmd setup` and `.\make.cmd dev`.

**With a real model.** Install [Ollama](https://ollama.com), then:

```sh
make model
make experiment SCENARIO=permission-integrity PROVIDER=ollama
```

This downloads qwen2.5:3b (1.9 GB) once. A live run takes one to three minutes on a 4 GB graphics card.

**On the command line.** `theseus run` works without the page and suits CI:

```sh
theseus run side-effects --original 0.1.26 --candidate 0.1.27 --provider scripted
```

| Exit code | |
|---|---|
| 0 | every check passed |
| 1 | a check failed |
| 2 | inconclusive, incomplete or stopped |
| 3 | the experiment could not run |

| Command | |
|---|---|
| `make setup` | the lab, its tests and one isolated environment per OpenMinion version |
| `make dev` | the page |
| `make test` | lint and all tests, about ten minutes |
| `make experiment` | all five scenarios, scripted |

Settings are in [.env.example](.env.example).

## How the SDK is used

The agent is a plain OpenMinion agent. [`theseus/runtime/worker.py`](theseus/runtime/worker.py) is the whole integration:

```python
runtime = APIRuntime.from_config_path(config, home_root=home, data_root=data)

with Agent(runtime=runtime, instructions=..., tools=[get_order, prepare_ingredient, cook_dish, ...],
           session_id="service") as agent:
    result = agent.run(message, thread_id=stored_thread, approval_callback=ask_the_operator)
```

1. The kitchen manager works on 0.1.24 with custom `@tool` functions and the native `memory.write`.
2. `runtime.close()` ends the last writer. The lab proves it, then copies and hashes every database.
3. Two forks are made. One is reopened on 0.1.24, the other goes through the documented cold upgrade to 0.1.25.
4. Both continue the stored thread with the same messages. `action_policy` decides what needs a person.
5. Deterministic checks compare the kitchens, the stored history and the recorded model requests.

Each version runs in its own environment and process. No two versions ever open the same database, and nothing inside OpenMinion is changed. The agent has kitchen tools only: no shell, no files, no network.

More in [How the lab works](docs/how-it-works.md) and the [SDK capability audit](docs/sdk-capability-audit.md).

## Building blocks tested

| Building block | What worked | What did not |
|---|---|---|
| Agent execution | Every resumed turn ran to its end on both versions | Long `instructions` are cut without a signal (T-01) |
| Models | Ollama, with native tool calls | The configured temperature is not sent (T-04) |
| Tools | Custom tools with scopes, errors, results | Calls without `task_update` are dropped on resumed threads (T-03). A repeated call after a failure does not run (T-08) |
| Permissions | `auto` and `ask` rules, allow and deny, also after the upgrade | |
| Sessions | Every message and event survived, threads continue | `session_id` alone does not continue a conversation (T-02). A copied home writes into the original (T-06) |
| Memory | Records survive the upgrade and reach new sessions | The runtime's own note can displace them (T-05). Room for about two facts (T-09) |
| Diagnostics | Migration on first open, from 0.1.19 too | `storage verify` does not check the home (T-07) and reports a failed check as passed (T-10) |

Not tested: skills, delegation, scheduling, PostgreSQL, Cortensor Portal and Gemma 4. I had no access to Portal. Its provider is configured in the lab but has never been run.

## What we learned

1. **Compare with a control.** In two of three memory runs the new version looked better than the old one. It was chance: the model happened not to write the note that hides the fact. Without a control arm and the recorded requests, that would have been published as an improvement.
2. **Look at the request, not at the answer.** Most surprises were visible only in what the runtime sent to the model. A supported way to see the final request would help every OpenMinion builder.
3. **Silence is the common thread.** Cut instructions, cut memory, an ignored temperature and a dropped tool call all end in a normal-looking result. One field in `AgentRunResult` that lists what was shortened or refused would have saved most of the search.
4. **A copied home is not independent.** Anyone who rehearses an upgrade on a copy should know about the absolute `storage.path`.
5. **Use both kinds of runs.** Scripted runs isolate the runtime, but only the live ones found T-05.

## Evidence

[`evidence/`](evidence) holds every run of the final batch, the bad ones included, the runs from 0.1.19, to 0.1.26 and to 0.1.27, and the run from the video. Each folder has the events, both kitchens, the ledger, the snapshot hashes, the upgrade steps, all checks with their reasons, a report and a `reproduce.sh`. The page replays them without a model or an internet connection and labels them as recordings.

One scenario is a planted defect: the lab itself serves a dish twice in the upgraded kitchen, to show that the checks notice. It is labelled SYNTHETIC everywhere and is not an OpenMinion finding.

## Limits

- One workflow, one small local model, Windows for the live runs.
- 0.1.24, 0.1.25, 0.1.26 and 0.1.27 share a database schema. The scripted runs from 0.1.19 cross two schema changes.
- A pass means that these checks held in these runs. It does not certify a release.

## Credits

- [OpenMinion](https://github.com/OpenMinion/openminion), the runtime under test
- [Factory Skill](https://github.com/AirsupHQ/factory-skill) (MIT), whose kit draws the kitchens. [What was used and what was left out](web/vendor/factory/README.md)
- [three.js](https://threejs.org) (MIT), and the fonts in [web/fonts](web/fonts) with their licences
- Developed with AI assistance

MIT, see [LICENSE](LICENSE). All guests, orders and allergies are invented.
