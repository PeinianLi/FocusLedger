"""Task 3. Infer a two-party settlement hypothesis from a frozen Task 1 window."""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, localcontext
from graphlib import TopologicalSorter
from zoneinfo import ZoneInfo

from focusledger.services.event_linking import _nodes
from focusledger.services.events import _before
from focusledger.services.node_extraction import Complete, ExtractionError
from focusledger.services.settlement_model import Reviewer, _amounts


def fen(amount: Decimal, factor: Decimal = Decimal(1)) -> int:
    """Exact integer money. Never silently round a fractional fen."""
    with localcontext() as ctx:
        ctx.prec = 48
        value = amount * factor * 100
        if value != value.to_integral_value() or not 0 <= value < 10**14:
            raise ExtractionError("Unrepresentable CNY amount.")
        return int(value)


def reconcile(due: int, paid: int, proposal: int, accepted: bool) -> dict:
    """Keep the balance at transfer time separate from subsequent concessions."""
    if any(type(n) is not int or n < 0 for n in (due, paid, proposal)) or not paid:
        raise ExtractionError("Invalid integer amount.")
    gap = due - paid
    credit = proposal if accepted and 0 < proposal <= gap else 0
    return dict(due_fen=due, paid_fen=paid, gap_fen=gap, proposal_fen=proposal,
                offset_fen=credit, balance_fen=gap - credit)


def _extract(before, reviewer):
    claims, payments, replaced = [], [], {}
    history = []
    for i, row in enumerate(before):
        fact = reviewer.read(row)
        if not fact:
            continue
        kind, value, rate = fact
        key = row["id"]
        if kind == "payment":
            payments.append((i, value))
            continue
        if history:
            old = reviewer.revision(history, before[max(0, i - 2):i + 1])
            if old:
                prior = history[old - 1]["id"]
                if prior in replaced:
                    raise ExtractionError("Conflicting revisions to the same claim.")
                replaced[prior] = key
        history.append(row)
        claims.append(dict(id=key, kind=kind, face=str(value), factor=str(rate),
                           gross_fen=fen(value, rate), prior_fen=0, anchor=key))
    return claims, payments, replaced


def _allocate(before, claims, payments, reviewer, earlier):
    # A receipt alone says nothing about its purpose. Require a separate proof
    # stating both amounts and a unique match, never search subsets for a fit.
    credits, unresolved, used = [], [], set()
    for i, value in payments:
        receipt = before[i]["id"]
        amount = format(value.normalize(), "f")
        matches = []
        for row in before[i + 1:]:
            if amount not in _amounts(row["what"]) or not earlier(receipt, row["id"]):
                continue
            total, paid = reviewer.proof(row)
            if paid == value and total >= paid:
                matches.extend((c, row["id"]) for c in claims
                               if c["gross_fen"] == fen(total) and earlier(c["id"], receipt))
        if len(matches) != 1:
            unresolved.append(receipt)
            continue
        claim, proof = matches[0]
        if proof in used or claim["prior_fen"]:
            unresolved.append(receipt)
            continue
        used.add(proof)
        claim.update(prior_fen=fen(value), anchor=proof)
        credits.append(dict(payment=receipt, proof=proof, claim=claim["id"], amount_fen=fen(value)))
    return credits, unresolved


def _select(claims, rows, reviewer):
    candidates, lines = [], []
    for c in claims:
        key = c["id"]
        row = rows[key]
        gross, paid = Decimal(c["gross_fen"]) / 100, Decimal(c["prior_fen"]) / 100
        if gross <= paid:
            continue
        label = "换汇" if c["kind"] == "exchange" else "个人份额"
        desc = row["what"]
        if paid:
            desc += " " + rows[c["anchor"]]["what"]
        candidates.append(row)
        lines.append(f"{len(candidates)} | {label} | 原额 {gross:.2f} | 已收 {paid:.2f} | 未付 {gross-paid:.2f} | {desc}")
    return reviewer.group(candidates, lines) if candidates else []


def _graph(nodes, packet, target, response, amounts):
    """A computation graph over the original observations, with explicit evidence edges."""
    derived, edges = [], []
    order = TopologicalSorter()
    for n in nodes:
        order.add(n["id"])

    def event(key, kind, value):
        derived.append(dict(id=key, type=kind, amount_fen=value, currency="CNY", status="hypothesis"))

    def edge(start, end, rel):
        edges.append(dict(src=start, dst=end, rel=rel))
        order.add(end, start)

    for old, new in packet["replaced"].items():
        edge(old, new, "revised_by")
    for credit in packet["credits"]:
        edge(credit["claim"], credit["payment"], "partly_paid_by")
        edge(credit["payment"], credit["proof"], "confirmed_by")
    for claim in packet["claims"]:
        key = claim["id"]
        if key not in packet["selected"]:
            continue
        anchor = claim["anchor"]
        if claim["kind"] == "exchange" or claim["prior_fen"]:
            net = "D:net:" + key
            event(net, "remaining_share", claim["gross_fen"] - claim["prior_fen"])
            edge(key, net, "original_amount")
            if anchor != key:
                edge(anchor, net, "payment_evidence")
            anchor = net
        edge(anchor, "D:due", "included_in")

    event("D:due", "proposed_total", amounts["due_fen"])
    event("D:gap", "transfer_shortfall", amounts["gap_fen"])
    event("D:balance", "remaining_balance", amounts["balance_fen"])
    edge("D:due", target, "possibly_paid_by")
    edge("D:due", "D:gap", "minuend")
    edge(target, "D:gap", "subtrahend")
    edge("D:gap", "D:balance", "unadjusted")
    prior = target
    if "question" in response:
        edge("D:due", response["question"], "possibly_disputed")
        edge(target, response["question"], "questioned_by")
        prior = response["question"]
    if "proposal" in response:
        edge(prior, response["proposal"], "proposal")
        if "accept" in response:
            edge(response["proposal"], response["accept"], "accepted_by")
            if amounts["offset_fen"]:
                event("D:offset", "accepted_offset", amounts["offset_fen"])
                edge(response["accept"], "D:offset", "acknowledgement")
                edge(response["proposal"], "D:offset", "amount")
                edge("D:offset", "D:balance", "deduct")
    return dict(derived_nodes=derived, derived_edges=edges, order=list(order.static_order()))


def derive(data: dict, complete: Complete, *, payer: str, payee: str, target: str) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("zone"), str):
        raise ExtractionError("A Task 1 packet with a zone is required.")
    if payer.casefold() == payee.casefold() or not all(re.fullmatch(r"[\w .-]{1,64}", x)
                                                       and x.strip() == x for x in (payer, payee)):
        raise ExtractionError("Provide two distinct names.")
    zone = ZoneInfo(data["zone"])
    timeline = _nodes(data, zone)
    ids = [n.event.id for n in timeline]
    if target not in ids or len(ids) > 256:
        raise ExtractionError("Select an existing transfer in a short window (up to 256 nodes).")
    rows = {n["id"]: n for n in data["nodes"]}
    start = {n.event.id: n.observed[0] for n in timeline}
    end = {n.event.id: n.observed[-1] for n in timeline}

    def earlier(a, b):
        return _before(end[a], start[b], zone)

    before = [rows[k] for k in ids if earlier(k, target)]
    after = [rows[k] for k in ids if earlier(target, k)]
    if len(before) + len(after) + 1 != len(ids):
        raise ExtractionError("Ambiguous or overlapping transfer time.")
    reviewer = Reviewer(complete, payer, payee)
    claims, payments, replaced = _extract(before, reviewer)
    active = [c for c in claims if c["id"] not in replaced]
    credits, unresolved = _allocate(before, active, payments, reviewer, earlier)
    selected = _select(active, rows, reviewer)
    packet = dict(claims=claims, replaced=replaced, credits=credits,
                  unresolved_payments=unresolved, selected=selected)
    # Freeze membership before the model sees the target amount or later discussion.
    preimage = json.dumps(packet, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(preimage).hexdigest()
    cutoff = len(reviewer.trace)
    due = sum(c["gross_fen"] - c["prior_fen"] for c in active if c["id"] in selected)
    paid = fen(reviewer.receipt(rows[target]))
    response, proposed = reviewer.followup(after)
    if any(not earlier(a, b) for a, b in zip(list(response.values()), list(response.values())[1:])):
        raise ExtractionError("Cannot establish response order.")
    amounts = reconcile(due, paid, fen(proposed), "accept" in response)
    uncertain = unresolved or not selected or ("accept" in response and not amounts["offset_fen"])
    state = "needs_review" if uncertain else ("balanced" if not amounts["balance_fen"] else "open")
    graph = _graph(data["nodes"], packet, target, response, amounts)
    return dict(version="settlement-v1", payer=payer, payee=payee, currency="CNY",
                zone=data["zone"], nodes=data["nodes"], target=target, pre_transfer=packet,
                pre_transfer_sha256=digest, selection_calls=cutoff, response=response,
                amounts=amounts, status=state, calls=len(reviewer.trace), trace=reviewer.trace, **graph)
