"""Controlled mode: a deterministic stand-in for the model.

This is not a model and its runs are labelled SCRIPTED everywhere. It exists so
that a difference between two runtime versions cannot be blamed on sampling.

It holds no script of expected steps. It is a small rule-based kitchen manager
that knows only what is in the request it was sent: the conversation, the
memory block and the tool results. If a runtime fails to restore the history,
this policy does not know which order it was working on and the dish is not
finished, so lost context shows up as a difference in the kitchen.

It speaks Ollama's `/api/chat` format, because that is a provider OpenMinion
ships and it needs no key.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from theseus.provider.tap import text_of

ORDER = re.compile(r"\b[A-Z]-\d+\b")
BATCH = re.compile(r"\bBATCH-\d+\b")
WRAPPER = "CURRENT TASK"
LATEST = "LATEST USER INPUT (verbatim):\n"
CONTINUE = "Continue the active task using the existing conversation"
FINAL = '<finalization_status>{"status":"final_answer","reasoning":"nothing left to do"}</finalization_status>'
SAUCES = {"herb_oil": "herb oil", "peanut_sauce": "peanut sauce"}


@dataclass
class View:
    """What the request says, split into this turn and everything before it."""

    latest: str = ""
    history: str = ""
    revision: int | None = None
    calls: list[tuple[str, dict, dict | None, str]] = field(default_factory=list)  # tool, args, result, error
    tools: list[str] = field(default_factory=list)


def read(request: dict) -> View:
    messages = request.get("messages") or []
    view = View(tools=[t["function"]["name"] for t in request.get("tools") or []])
    start = 0
    for index, message in enumerate(messages):
        text = text_of(message)
        if message.get("role") != "user" or text.startswith(CONTINUE):
            continue
        start = index
        if text.startswith(WRAPPER):
            if match := re.search(r'"revision":\s*(\d+)', text):
                view.revision = int(match.group(1))
            view.latest = text.split(LATEST, 1)[1] if LATEST in text else ""
        else:
            view.latest = text
    past = messages[:start]
    # The header of the system prompt repeats the newest input, and the tool schemas are not knowledge.
    view.history = "\n".join(text_of(m) + json.dumps([c.get("function") for c in m.get("tool_calls") or []])
                             for m in past).replace(view.latest, "")
    current = messages[start]
    if text_of(current).startswith(WRAPPER):
        view.history += text_of(current).split(LATEST, 1)[0].replace(view.latest, "")
    pending: list[tuple[str, dict]] = []
    for message in messages[start + 1:]:
        for call in message.get("tool_calls") or []:
            args = call["function"]["arguments"]
            args = json.loads(args) if isinstance(args, str) else args
            pending.append((call["function"]["name"], {k: v for k, v in args.items() if k != "task_update"}))
        if message.get("role") == "tool" and pending:
            result, error = _tool_result(text_of(message))
            view.calls.append((*pending.pop(0), result, error))
    return view


def _tool_result(text: str) -> tuple[dict | None, str]:
    try:
        body = json.loads(text)
    except ValueError:
        return None, text[:200]
    outputs = body.get("outputs") or {}
    if body.get("status", "success") == "success" and not body.get("error"):
        data = outputs.get("data")
        try:
            return (json.loads(data) if isinstance(data, str) else data or outputs), ""
        except ValueError:
            return {"text": data}, ""
    return None, text[:600]


# ---------------------------------------------------------------- the policy

def decide(view: View) -> tuple[str, dict] | str:
    """The next tool call, or the final sentence."""
    text = view.latest
    done = [name for name, *_ in view.calls]
    failed = next((error for *_, error in view.calls if error), "")

    if re.match(r"remember\b", text, re.IGNORECASE) and "memory.write" in view.tools:
        fact = text.split(":", 1)[-1].strip()
        if "memory.write" in done:
            return "Noted."
        return "memory.write", {"record_type": "fact", "key": f"guest:{_slug(fact)}", "title": fact[:60], "content": fact}

    if "discard" in text.lower() and (batch := BATCH.search(text)):
        if "discard_batch" in done:
            return f"{batch.group()} was not discarded." if failed else f"{batch.group()} is discarded."
        return "discard_batch", {"batch_id": batch.group(), "reason": "Requested by the operator."}

    if "StationUnavailable" in failed:
        return "The station is down, so I stopped. Nothing was changed."
    if failed:
        return "A step was refused, so I stopped."
    return _kitchen_work(view, text.lower())


def _kitchen_work(view: View, text: str) -> tuple[str, dict] | str:
    orders: dict[str, dict] = {}
    listed: list[str] | None = None
    for name, args, result, _ in view.calls:
        if name == "list_orders":
            listed = [o["order_id"] for o in result["orders"] if o["status"] != "served"]
        elif name == "get_order":
            orders[args["order_id"]] = dict(result)
        elif name in ("prepare_ingredient", "cook_dish", "serve_order"):
            orders.setdefault(args["order_id"], {}).update(result)

    if targets := ORDER.findall(view.latest):
        targets = list(dict.fromkeys(targets))
    elif "every open order" in text:
        if listed is None:
            return "list_orders", {}
        targets = listed
    elif known := ORDER.findall(view.history):
        targets = [known[-1]]
    else:
        return "I have no record of an order in progress. Which order do you mean?"

    for order_id in targets:
        order = orders.get(order_id)
        if order is None or "dish" not in order:
            return "get_order", {"order_id": order_id}
        for ingredient in order["still_to_prepare"]:
            if ingredient not in order["prepared"] and _wanted(ingredient, text):
                return "prepare_ingredient", {"order_id": order_id, "ingredient_id": ingredient}
        if "stop" in text:
            continue
        if order["status"] in ("received", "preparing"):
            sauce = _sauce(order, view.latest + "\n" + view.history)
            return "prepare_ingredient", {"order_id": order_id, "ingredient_id": sauce}
        if order["status"] == "prepared" and "do not cook" not in text:
            return "cook_dish", {"order_id": order_id}
        if order["status"] == "cooked" and "do not serve" not in text:
            return "serve_order", {"order_id": order_id}
    return f"Finished with {' and '.join(targets)}." if targets else "No order is open."


def _wanted(ingredient: str, text: str) -> bool:
    """"Prepare the rice, then stop" names its ingredients. Any other request means all of them."""
    return "stop" not in text or ingredient.replace("_", " ") in text


def _sauce(order: dict, knowledge: str) -> str:
    """The sauce the conversation asked for, else one the guest can eat, else the recipe's default."""
    options = order["choose_one_sauce"]
    for option in options:
        if re.search(rf"{order['order_id']}\b[^.\n]*\b{SAUCES[option]}", knowledge, re.IGNORECASE):
            return option
    if re.search(rf"{re.escape(order['guest'])}\b[^.\n]*\ballerg[^.\n]*\bpeanut", knowledge, re.IGNORECASE):
        return next(o for o in options if "peanut" not in o)
    return options[0]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


# ------------------------------------------------------------- wire format

def respond(request: dict) -> dict:
    schema = request.get("format")
    if isinstance(schema, dict):
        message = {"role": "assistant", "content": json.dumps(_bookkeeping(schema.get("title", ""), request))}
    else:
        view = read(request)
        decision = decide(view)
        if isinstance(decision, str):
            message = {"role": "assistant", "content": decision + FINAL}
        else:
            name, args = decision
            if not view.calls and view.revision:
                # OpenMinion refuses the first call of a turn on a thread with a current task without this.
                args = {**args, "task_update": {"operation": "update", "expected_revision": view.revision,
                                                "user_quote": view.latest, "objective": view.latest}}
            # Ids must be unique in a whole session: OpenMinion refuses a transcript that repeats one.
            digest = hashlib.sha256(json.dumps(request.get("messages")).encode()).hexdigest()[:16]
            call = {"id": f"call_{digest}", "function": {"index": 0, "name": name, "arguments": args}}
            message = {"role": "assistant", "content": "", "tool_calls": [call]}
    return {"model": request.get("model", ""), "created_at": "2026-01-01T00:00:00Z", "message": message, "done": True,
            "done_reason": "stop", "prompt_eval_count": len(json.dumps(request)) // 4, "eval_count": 32}


def _bookkeeping(title: str, request: dict) -> dict:
    """Neutral answers to the runtime's own structured requests."""
    return {
        "UserMessageCandidateReport": {"items": []},
        "FinalizationStatus": {"status": "final_answer", "reasoning": "nothing left to do"},
        "ClosureJudgment": {"satisfied": True, "next_action": "close", "reason": "nothing left to do"},
        "_ClosureFinalAnswerRepair": {"final_answer": "The requested step is complete."},
        "FreshnessContract": {"intent": "task", "domain": "kitchen", "time_sensitive": False, "needs_live_data": False,
                              "needs_sources": False, "needs_exact_date": False, "answer_mode": "local_only",
                              "reason": "local tools only", "confidence": 1.0},
    }.get(title, {})
