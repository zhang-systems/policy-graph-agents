# Training data for deep KiL on Qwen3-8B (09Q).
# Brief: "trajectories come from a strong API model, filtered to successful and policy-compliant runs"
# and "a loss that penalizes actions whose graph preconditions are unmet in the dialogue so far".
#   source    = the Gemini (API model) dialogues of Part 1 (settings_deep.SOURCE_DIRS)
#   positive  = a dialogue that passed (reward 1) AND broke no graph precondition anywhere
#   negative  = one tool call whose graph preconditions were unmet in the dialogue before it,
#               with that dialogue (the loss pushes the call's probability down)
# A graph precondition is "unmet" when it is shown false, the same rule as the validator:
#   data      the action's data conditions (policy_checker.check, the graph's 24 data rules)
#   G1        write calls of the 5 actions G1 applies to: the action details were listed and the
#             user's last message is an explicit yes
#   G3        a tool call and a reply to the user in the same turn
#   B5        book_reservation: the agent asked about travel insurance before booking
#   R3        send_certificate: the user asked for compensation before it
# Dialogue conditions that need judgement (R1 / R2 complaint subject, C2 reason) are unknown here
# and never count as unmet, as in the validator. Every example keeps its task id, so the model
# for fold f never sees the test tasks of fold f (2 folds: even and odd task ids).
import json
import os
import random
import re
from collections import Counter

import passk
import policy_checker as pc
import violations as V
from settings_deep import SOURCE_DIRS, MAX_POS_PER_TASK, SEED
from tau_bench.envs.airline.data import load_data
from tau_bench.envs.airline.tools import ALL_TOOLS
from tau_bench.envs.airline.wiki import WIKI

TOOLS_INFO = [t.get_info() for t in ALL_TOOLS]
N_TASKS = 50
N_FOLDS = 2          # even / odd tasks: 5 folds would take about 29 h of QLoRA training on an L4
YES = re.compile(r"\b(yes|yeah|yep|yup|confirm(ed)?|go ahead|proceed|sure|please do|do it|sounds good|"
                 r"that'?s (fine|correct|right)|ok(ay)?|correct)\b", re.I)
ASKS_COMP = re.compile(r"compensat|refund|reimburs|voucher|certificate|make (it|this) up|goodwill|credit", re.I)
G1_TOOLS = {"book_reservation", "update_reservation_flights", "update_reservation_baggages",
            "update_reservation_passengers"}          # G1 applies_to (upgrade_cabin is update_reservation_flights)
REASONS = ["data", "G1 no yes", "G1 no details", "G3 call and reply", "B5 no insurance question",
           "R3 not asked for"]


def fold_of(task):
    return task % N_FOLDS


def fold_tasks(f):
    return [t for t in range(N_TASKS) if fold_of(t) == f]


def details(name, kw, data=None):
    """The values the agent must state before the call (G1: "list the action details").
    A cabin change on update_reservation_flights keeps the flights, so there the new cabin is the
    detail, not the flight numbers."""
    flights = [f.get("flight_number") for f in kw.get("flights") or [] if isinstance(f, dict)]
    rid = kw.get("reservation_id")
    if name == "update_reservation_flights" and data is not None:
        res = data["reservations"].get(rid) or {}
        same = {f.get("flight_number") for f in res.get("flights", [])} == set(flights)
        if same:
            return [v for v in (rid, kw.get("cabin")) if v]
    return [v for v in {"book_reservation": flights,
                        "update_reservation_flights": [rid] + flights,
                        "update_reservation_baggages": [rid, kw.get("total_baggages")],
                        "update_reservation_passengers": [rid] + [p.get("first_name") for p in kw.get("passengers") or []
                                                                  if isinstance(p, dict)]}.get(name, [])
            if v not in (None, "")]


def unmet(traj, graph):
    """[(index of the assistant message, [reasons])] for every tool call whose graph preconditions
    were unmet in the dialogue before it. Replays every call on a fresh database copy."""
    traj = [m for m in traj if isinstance(m, dict)]
    obs = {m["tool_call_id"]: m["content"] for m in traj if m.get("role") == "tool"}
    data, hist, out = load_data(), [], []
    last_user, said, wrote, agent_text, user_text = "", "", False, "", ""
    for i, m in enumerate(traj):
        role = m.get("role")
        if role == "user":
            last_user = m.get("content") or ""
            user_text += " " + last_user
            if wrote:
                said, wrote = "", False                       # a new request: explain again
        if role != "assistant":
            continue
        text = (m.get("content") or "").strip()
        said += " " + text.lower()
        agent_text += " " + text.lower()
        why = set()
        if text and m.get("tool_calls"):
            why.add("G3 call and reply")
        for c in m.get("tool_calls") or []:
            name = c["function"]["name"]
            try:
                kw = json.loads(c["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                continue
            if name not in V.TOOLS or not isinstance(kw, dict) or c.get("id") not in obs:
                continue
            if name in pc.WRITE_TOOLS and pc.check(name, kw, data, hist, graph):
                why.add("data")
            if name in G1_TOOLS:
                if not YES.search(last_user):
                    why.add("G1 no yes")
                if not all(str(v).lower().replace('_', ' ') in said.replace('_', ' ') for v in details(name, kw, data)):
                    why.add("G1 no details")
            if name == "book_reservation" and "insurance" not in agent_text:
                why.add("B5 no insurance question")
            if name == "send_certificate" and not ASKS_COMP.search(user_text):
                why.add("R3 not asked for")
            if str(obs[c["id"]]).startswith(V.BLOCK_TAG):
                continue                                       # the validator did not run it
            try:
                res = V.TOOLS[name].invoke(data=data, **kw)
            except Exception as e:
                res = f"Error: {e}"
            if name in pc.WRITE_TOOLS and not str(res).startswith("Error"):
                hist.append({"name": name, "kwargs": kw})
                wrote = True
        if why:
            out.append((i, sorted(why)))
    return out


def clean(traj):
    """Messages in the chat format the model is trained on. The system prompt is always the prose
    wiki: in the deep arm the graph lives in the weights, not in the prompt."""
    out = []
    for m in traj:
        role = m.get("role")
        if role == "system":
            out.append({"role": "system", "content": WIKI})
        elif role == "user":
            out.append({"role": "user", "content": m.get("content") or ""})
        elif role == "assistant":
            msg = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                calls = []
                for c in m["tool_calls"]:
                    try:
                        args = json.loads(c["function"]["arguments"] or "{}")
                    except json.JSONDecodeError:
                        return None
                    calls.append({"id": c["id"], "type": "function",
                                  "function": {"name": c["function"]["name"], "arguments": args}})
                msg["tool_calls"] = calls
            out.append(msg)
        elif role == "tool":
            out.append({"role": "tool", "tool_call_id": m.get("tool_call_id"), "content": str(m.get("content"))})
    return out


def build(root, out_path):
    """Write every positive and negative example to one .jsonl file; return (positives, negatives)."""
    graph = pc.load_graph()
    rng = random.Random(SEED)
    pos, neg = [], []
    for d in SOURCE_DIRS:
        tab = passk.table(os.path.join(root, d))
        for trial, rows in sorted(tab.items()):
            for t, r in sorted(rows.items()):
                traj = [m for m in (r.get("traj") or []) if isinstance(m, dict)]
                if not traj or passk.is_error(r):
                    continue
                bad = unmet(traj, graph)
                blocked = any(str(m.get("content", "")).startswith(V.BLOCK_TAG)
                              for m in traj if m.get("role") == "tool")
                if r["reward"] >= 1 - 1e-6 and not bad and not blocked:
                    msgs = clean(traj)
                    if msgs:
                        pos.append({"task": t, "arm": d, "trial": trial, "kind": "pos", "messages": msgs})
                for i, why in bad:
                    msgs = clean(traj[: i + 1])
                    if msgs and msgs[-1]["role"] == "assistant":
                        neg.append({"task": t, "arm": d, "trial": trial, "kind": "neg", "why": why,
                                    "messages": msgs})
    by_task = {}                                           # cap good dialogues per task
    for e in pos:
        by_task.setdefault(e["task"], []).append(e)
    pos = []
    for t, es in sorted(by_task.items()):
        rng.shuffle(es)
        pos += es[:MAX_POS_PER_TASK]
    with open(out_path, "w") as f:
        for e in pos + neg:
            f.write(json.dumps(e) + "\n")
    return pos, neg


def load(path, fold, kinds=("pos", "neg")):
    """Training examples for one fold: every task except the fold's test tasks."""
    test = set(fold_tasks(fold))
    out = []
    for line in open(path):
        e = json.loads(line)
        if e["kind"] in kinds and e["task"] not in test:
            out.append(e)
    return out


HEAD, END = "<|im_start|>assistant\n", "<|im_end|>"


def encode(tok, msgs, last_only, max_len):
    """Token ids + a mask of the tokens the loss uses: the agent's turns (only the last one for a
    negative, the penalized action). None if too long or empty."""
    text = tok.apply_chat_template(msgs, tools=TOOLS_INFO, tokenize=False, enable_thinking=False)
    enc = tok(text, return_offsets_mapping=True, add_special_tokens=False)
    ids, offs = enc["input_ids"], enc["offset_mapping"]
    if len(ids) > max_len:
        return None
    spans, at = [], 0
    while True:
        s = text.find(HEAD, at)
        if s < 0:
            break
        e = text.find(END, s)
        if e < 0:
            break
        spans.append((s + len(HEAD), e + len(END)))
        at = e
    if not spans:
        return None
    if last_only:
        spans = spans[-1:]
    mask = [any(a <= st < b for a, b in spans) for st, _ in offs]
    return (ids, mask) if any(mask[1:]) else None


def stats(path):
    rows = []
    for f in range(N_FOLDS):
        ex = load(path, f)
        c = Counter(e["kind"] for e in ex)
        why = Counter(w for e in ex if e["kind"] == "neg" for w in e["why"])
        rows.append({"fold": f, "test tasks": " ".join(map(str, fold_tasks(f))),
                     "train tasks": len({e["task"] for e in ex}), "positives": c["pos"], "negatives": c["neg"],
                     **{f"neg: {k}": why[k] for k in REASONS}})
    return rows
