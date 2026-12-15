# Hackathon #5 submission

Submitted as [cortensor/community-projects#162](https://github.com/cortensor/community-projects/pull/162). This page shows where each item of the checklist is.

## THESEUS: The Kitchen

Same kitchen. Same orders. Different runtime. Can the agent survive the upgrade?

THESEUS is a behavioural compatibility test for persistent OpenMinion agents. A kitchen manager built with the Python SDK works on one version. In the middle of the job its runtime is closed, snapshotted and forked. One copy continues on the old version, the other after the documented upgrade, with the same messages. The lab compares the two kitchens, the stored history and the model traffic, and exports the evidence.

**Who it is for.** Anyone who runs an OpenMinion agent with sessions, memory or approvals and has to decide whether to upgrade. The command line returns an exit code, so it can run in CI before a release. New scenarios are Python files.

| Checklist | |
|---|---|
| Public repository and README | [README](../README.md) |
| SDK workflow | [How the SDK is used](../README.md#how-the-sdk-is-used), [How the lab works](how-it-works.md) |
| Working example | `make setup`, then `make dev` or `make experiment` |
| Real model-backed run | 26 live runs in [`evidence/`](../evidence): 15 from 0.1.24 to 0.1.25, 5 to 0.1.26, 5 to 0.1.27, and the one the video shows from start to end |
| Demo video | [demo.mp4](demo.mp4) |
| Building Blocks Tested | [README](../README.md#building-blocks-tested) |
| What We Learned | [README](../README.md#what-we-learned) |
| Bugs with steps, expected, actual and evidence | [Findings](findings.md), [repro scripts](../repro) |
| Security-sensitive findings | One, held back and prepared for private disclosure |

**For the bonus criteria:** ten findings that reproduce without a model. Two are reported upstream and confirmed as bugs by the OpenMinion team ([#1080](https://github.com/openminion/openminion/issues/1080), [#1081](https://github.com/openminion/openminion/issues/1081)), with fix proposals waiting for their decision. Two more were reported and confirmed as bugs on 11 December 2026 ([#1097](https://github.com/openminion/openminion/issues/1097), [#1098](https://github.com/openminion/openminion/issues/1098)). The fix for #1097 is open as [#1102](https://github.com/openminion/openminion/pull/1102), and a proposal for #1098 is waiting for their decision. Also a reusable test harness, and a provider tap that shows what OpenMinion really sends to a model. Cortensor Portal was not tested, because I had no access, and neither was Gemma 4.
