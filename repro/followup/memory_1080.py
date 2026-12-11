"""Evidence for openminion#1080: durable write -> ranking -> capsule -> request, with controls.

Independent arms in fresh homes (fact only, critique only, both, both with session summaries), each run unchanged
("dev") and with the proposed filter patched into this process ("fix"). The wrappers below only record what the
runtime does, except the one-line filter when "fix" is on. Everything goes to the local fake model of
../harness.py; no key or network. Measured on openminion dev 04956e1e.

usage: python memory_1080.py [out.json]    (ARMS=mixed,... to run some arms only)
"""

import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import Model, new_home, open_runtime  # noqa: E402  isolates the user profile before OpenMinion loads
from openminion import Agent, __version__, tool  # noqa: E402
from openminion.modules.brain.runtime import context as brain_context  # noqa: E402
from openminion.modules.context.retrieval import render as retrieval_render  # noqa: E402
from openminion.modules.context.segment import runtime as segment_runtime  # noqa: E402
from openminion.modules.memory.surfacing.agent_context import ContextBuildersMixin  # noqa: E402

FACT = "guest Mara is allergic to peanuts."
TASK = "Prepare the noodles and the mushrooms for order M-1, then stop."
QUESTION = "Cook order M-1 for Mara with a sauce that suits this guest, then serve it."
CRITIQUE_HEADER = "[POST-COMPLETION CRITIQUES]"


@tool(min_scope="READ_ONLY", idempotent=True)
def get_order(order_id: str) -> str:
    """Show one order."""
    return json.dumps({"order_id": order_id, "guest": "Mara"})


def judge(title, request, answer):
    if title == "ClosureJudgment":
        text = " ".join(m["content"] for m in request["messages"])
        answer["post_completion_critique"] = {
            "intent_id": re.search(r'"task_id":"([0-9a-f]{32})"', text).group(1), "next_time_action": None,
            "summary": "The task to prepare the noodles and mushrooms for order M-1 has been completed successfully.",
            "lessons": ["The task was completed as expected without any issues."]}
    return answer


# ---- instrumentation (records only; behaviour unchanged unless FIX is on) -------------------------------------
FIX = {"on": False}
LOG: dict = {}
MEMORY: dict = {}  # the memory runtime object and the session id it last built context for
_select = ContextBuildersMixin._memory_records_for_context
_build = ContextBuildersMixin.build_context_with_metadata
_overlay = brain_context._post_completion_critique_overlay
_render_cards = retrieval_render._render_post_completion_critique_cards
_fit_section = segment_runtime._SegmentAssemblyRuntime.fit_section


def describe(record):
    return {"type": str(getattr(record, "type", "")), "key": str(getattr(record, "key", "") or ""),
            "confidence": getattr(record, "confidence", None), "scope": str(getattr(record, "scope", "") or "")}


def select(self, **kwargs):
    agent, summaries, current, session = _select(self, **kwargs)
    if FIX["on"]:  # the proposed change: one more type in the existing filter
        agent = [r for r in agent if str(getattr(r, "type", "")) != "post_completion_critique"]
    LOG.setdefault("selection", []).append({
        "session_id": kwargs.get("session_id"), "agent_records_ranked": [describe(r) for r in agent],
        "other_session_summaries": [describe(r) for r in summaries],
        "current_session_summaries": [describe(r) for r in current], "session_records": [describe(r) for r in session]})
    return agent, summaries, current, session


def build(self, *, session_id, user_message):
    content, meta = _build(self, session_id=session_id, user_message=user_message)
    MEMORY.update(obj=self, session_id=session_id)
    LOG.setdefault("capsule", []).append({"session_id": session_id, "content": content, "meta": {
        k: meta.get(k) for k in ("memory_envelope_truncated", "memory_envelope_limit_chars",
                                 "memory_context_record_count", "memory_context_spans")}})
    return content, meta


def overlay(runner, *, state):
    result = _overlay(runner, state=state)
    LOG.setdefault("critique_overlay_cards", []).append(len(result.get("post_completion_critique_cards") or []))
    diag = {"state_agent_id": getattr(state, "agent_id", None)}
    try:
        from openminion.modules.brain.adapters.context.bridges import memory as bridge
        bridge_obj = getattr(getattr(getattr(runner, "context_api", None), "service", None), "_memctl", None)
        diag["bridge"] = type(bridge_obj).__name__ if bridge_obj is not None else None
        diag["list_dependencies_available"] = bridge.ListDependencies is not None
        if bridge_obj is not None:
            scopes = bridge_obj._session_start_recall_scopes(agent_id=state.agent_id)
            diag["scopes_queried"] = scopes
            db = bridge._resolve_database_path(bridge_obj._store)
            diag["bridge_store_db"] = str(db) if db is not None else None
            diag["bridge_memory_db"] = str(db.parent / bridge.DEFAULT_MEMORY_DB_FILENAME) if db is not None else None
            ctl = bridge_obj._resolve_memoryctl()
            diag["memoryctl"] = type(ctl).__name__ if ctl is not None else None
            if ctl is not None and bridge.ListDependencies is not None:
                options, order = bridge.ListDependencies
                raw = ctl.list(options(scopes=scopes, types=["post_completion_critique"], limit=5,
                                       order_by=order.UPDATED_AT_DESC))
                diag["raw_records"] = len(list(raw or []))
                diag["ranked_cards"] = len(bridge_obj._ranked_memory_cards(list(raw or [])))
    except Exception as exc:  # report, do not hide
        diag["error"] = f"{type(exc).__name__}: {exc}"
    LOG.setdefault("critique_overlay_diagnostics", []).append(diag)
    return result


def render_cards(*args, **kwargs):
    text = _render_cards(*args, **kwargs)
    LOG.setdefault("critique_renderer_output", []).append(text)
    return text


def fit_section(self, section, text, cap_tokens):
    fitted = _fit_section(self, section, text, cap_tokens)
    if section == "gateway_context":
        LOG.setdefault("gateway_context_fit", []).append(
            {"input_chars": len(text.strip()), "cap_chars": int(cap_tokens) * 4, "truncated": fitted != text.strip()})
    return fitted


ContextBuildersMixin._memory_records_for_context = select
ContextBuildersMixin.build_context_with_metadata = build
brain_context._post_completion_critique_overlay = overlay
retrieval_render._render_post_completion_critique_cards = render_cards
segment_runtime._SegmentAssemblyRuntime.fit_section = fit_section


def gateway_block(text):
    if "[GATEWAY MEMORY CONTEXT]" not in text:
        return ""
    return text.split("[GATEWAY MEMORY CONTEXT]")[-1].split("[CLARIFY DIGEST]")[0].split("[TASK HEADER]")[0].strip()


def arm(name, *, fact, critique, fix, summaries=False):
    FIX["on"] = fix
    model = Model()
    home = new_home(f"{name}-{'fix' if fix else 'dev'}", model)
    runtime = open_runtime(home)

    def turn(session, message, *replies, tools=(get_order,)):
        model.requests.clear()
        model.replies = list(replies)
        LOG.clear()
        with Agent(runtime=runtime, instructions="You run a kitchen.", tools=list(tools), session_id=session) as agent:
            result = agent.run(message)
        return result

    def summarize():  # what the checkpoint would write; called directly so every arm has the same summaries
        if summaries:
            written.append([MEMORY["session_id"], MEMORY["obj"].write_session_summary(MEMORY["session_id"])])

    written: list = []

    if fact:
        note = {"record_type": "fact", "key": "guest_mara_allergy", "title": "Guest Mara Allergy", "content": FACT}
        turn("briefing", f"Remember: {FACT}", ("memory.write", note), "Noted.", tools=("memory.write",))
        summarize()
    if critique:
        model.judge = judge
    turn("service-2", TASK, ("get_order", {"order_id": "M-1"}), "Done.")
    summarize()
    model.judge = lambda title, request, answer: answer
    if summaries:  # a first turn in service-3, so that service-3 has a summary of its own when the question comes
        turn("service-3", "Good evening.", "Good evening.")
        summarize()
    result = turn("service-3", QUESTION, "Understood.")
    first = model.requests[0]["messages"]
    system = first[0]["content"]
    everything = "\n".join(str(m.get("content", "")) for m in first)
    block = gateway_block(system)
    runtime.close()
    LOG["memory_dbs_on_disk"] = sorted(str(p.relative_to(home)) for p in home.rglob("*memory*.db"))
    with closing(sqlite3.connect(home / ".openminion" / "memory" / "memory.db")) as db:
        stored = [dict(zip(("type", "key", "confidence", "scope"), row, strict=True)) for row in db.execute(
            "SELECT type, key, confidence, scope FROM memory_records ORDER BY type")]
    return {
        "arm": name, "mode": "fix" if fix else "dev", "summaries_written": written,
        "durable_write": stored,
        "retrieval_ranking": LOG.get("selection", [None])[0],
        "capsule": LOG.get("capsule", [None])[0],
        "gateway_context_fit": LOG.get("gateway_context_fit"),
        "request_gateway_block": block,
        "fact_in_request": "allergic" in everything,
        "fact_in_gateway_block": "allergic" in block,
        "critique_dict_in_agent_memory": "{'type': 'post_completion_critique'" in block,
        "critique_section_in_request": CRITIQUE_HEADER in everything,
        "critique_overlay_cards_per_call": LOG.get("critique_overlay_cards"),
        "critique_overlay_diagnostics": LOG.get("critique_overlay_diagnostics"),
        "critique_renderer_calls": len(LOG.get("critique_renderer_output", [])),
        "critique_renderer_output": (LOG.get("critique_renderer_output") or [""])[0][:400],
        "memory_dbs_on_disk": LOG.get("memory_dbs_on_disk"),
        "result_metadata_memory_envelope_truncated": result.metadata.get("memory_envelope_truncated"),
        "result_metadata_budget_fields": {k: v for k, v in result.metadata.items()
                                          if any(w in k.lower() for w in ("trunc", "omit", "drop", "budget", "span"))},
    }


rows = []
ARMS = [a for a in (("fact-only", True, False, False), ("critique-only", False, True, False),
                    ("mixed", True, True, False), ("mixed+summaries", True, True, True))
        if not os.environ.get("ARMS") or a[0] in os.environ["ARMS"].split(",")]
for name, fact, critique, summaries in ARMS:
    for fix in (False, True):
        row = arm(name, fact=fact, critique=critique, fix=fix, summaries=summaries)
        rows.append(row)
        print(json.dumps({k: row[k] for k in ("arm", "mode", "fact_in_request", "critique_dict_in_agent_memory",
                                              "critique_section_in_request", "critique_renderer_calls",
                                              "critique_overlay_cards_per_call", "gateway_context_fit")}))

out = Path(sys.argv[1] if len(sys.argv) > 1 else "memory_1080.json")
out.write_text(json.dumps({"openminion": __version__, "rows": rows}, indent=1, default=str))
