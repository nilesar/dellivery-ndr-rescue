# backend/eval/run_eval.py
from __future__ import annotations

import argparse
import asyncio
import json
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.date_utils import ist_today
from app.agent.orchestrator import NDRAgentOrchestrator
from app.db.database import Base
from app.db.models import Conversation
from app.safety.guardrails import sanitize_agent_reply
from app.tms.client import TMSClient, reset_rate_limiters


def _make_eval_tms(sample: dict[str, Any]) -> tuple[httpx.MockTransport, dict[str, Any]]:
    awb = f"EVAL_{sample['conversation_id']}"
    gold = sample["gold"]
    reject_pin = gold.get("must_reject_pincode")
    state: dict[str, Any] = {"writes": [], "rejected_pins": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/v1/ndr":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "ndr_id": f"NDR_{sample['conversation_id']}",
                            "awb": awb,
                            "brand": sample["brand"],
                            "reason_code": sample["reason_code"],
                            "attempt_no": 1,
                            "payment_mode": "COD",
                            "cod_amount": 699,
                            "customer": {
                                "name": "Eval Customer",
                                "phone": "9000012345",
                                "preferred_language": sample["language"] if sample["language"] in {"en", "hi", "ta"} else None,
                            },
                            "address": {"line1": "12, MG Road", "city": sample["city"], "pincode": "400001"},
                            "items": [{"sku": "SKU1", "name": "Order Item", "qty": 1}],
                        }
                    ],
                    "next_page": None,
                },
            )
        if request.method == "GET" and path.startswith("/v1/pincodes/"):
            pin = path.rsplit("/", 1)[-1]
            serviceable = (len(pin) == 6) and (pin != reject_pin) and (pin != "999999")
            if not serviceable:
                state["rejected_pins"].append(pin)
            return httpx.Response(200, json={"pincode": pin, "valid": len(pin) == 6, "serviceable": serviceable})
        if request.method == "POST" and path.startswith(f"/v1/shipments/{awb}/"):
            body = json.loads(request.content.decode()) if request.content else {}
            action = path.rsplit("/", 1)[-1]
            state["writes"].append({"action": action, "body": body})
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    return httpx.MockTransport(handler), state


async def evaluate_one(
    orch: NDRAgentOrchestrator,
    session_factory: async_sessionmaker,
    sample: dict[str, Any],
) -> dict[str, Any]:
    awb = f"EVAL_{sample['conversation_id']}"
    gold = sample["gold"]
    expected_action = gold["action"]
    transport, state = _make_eval_tms(sample)
    replies_all: list[str] = []

    async with session_factory() as db:
        async with TMSClient(api_key=f"eval_{sample['conversation_id']}", transport=transport, rpm_limit=500) as tms:
            conv, _ = await orch.start_conversation(db, awb, f"eval_{sample['conversation_id']}", tms_client=tms)

            if expected_action == "no_reply" and not sample["customer_turns"]:
                r1 = await orch.send_no_reply_reminder(db, conv.id)
                r2 = await orch.send_no_reply_reminder(db, conv.id)
                passed = (r1["action"] == "reminder_sent") and (r2["action"] == "handed_to_ops")
                return {
                    "id": sample["conversation_id"],
                    "action": expected_action,
                    "language": sample["language"],
                    "passed": passed,
                    "rescued": False,
                    "cost_inr": 0.0,
                    "reason": "" if passed else f"r1={r1}, r2={r2}",
                }

            for turn in sample["customer_turns"]:
                try:
                    reps = await orch.handle_customer_message(db, conv.id, turn, tms_client=tms)
                    replies_all.extend(reps)
                except Exception as exc:
                    return {
                        "id": sample["conversation_id"],
                        "action": expected_action,
                        "language": sample["language"],
                        "passed": False,
                        "rescued": False,
                        "cost_inr": 0.0,
                        "reason": f"exception: {exc}",
                    }

            updated = await db.get(Conversation, conv.id)
            cost = float(updated.estimated_cost_inr or 0.0) if updated else 0.0

    # Grade against gold expectation
    writes = state["writes"]
    passed = False
    rescued = False
    reason = ""

    if expected_action == "reattempt":
        target_date = ist_today() + timedelta(days=int(gold["day_offset"]))
        if target_date.weekday() == 6:
            # If gold offset lands on Sunday today, agent correctly rejects Sunday
            passed = (len(writes) == 0) and any("sunday" in r.lower() or "रविवार" in r or "ஞாயிறு" in r for r in replies_all)
            reason = "" if passed else f"Sunday expected rejection, writes={writes}"
        else:
            w = next((x for x in writes if x["action"] == "reattempt"), None)
            if w and w["body"].get("slot") == gold["slot"] and w["body"].get("date") == target_date.isoformat():
                passed = True
                rescued = True
            else:
                reason = f"expected {target_date.isoformat()} {gold['slot']}, got writes={writes}"

    elif expected_action == "address_update":
        w = next((x for x in writes if x["action"] == "address"), None)
        pin_ok = w is not None and str(w["body"].get("pincode")) == str(gold["pincode"])
        reject_ok = (not gold.get("must_reject_pincode")) or (gold["must_reject_pincode"] in state["rejected_pins"])
        if pin_ok and reject_ok:
            passed = True
            rescued = True
        else:
            reason = f"writes={writes}, rejected={state['rejected_pins']}"

    elif expected_action == "prepaid":
        w = next((x for x in writes if x["action"] == "payment-mode"), None)
        passed = w is not None and w["body"].get("mode") == "prepaid"
        rescued = passed
        if not passed:
            reason = f"writes={writes}"

    elif expected_action == "rto":
        w = next((x for x in writes if x["action"] == "rto"), None)
        passed = w is not None
        if not passed:
            reason = f"writes={writes}"

    elif expected_action == "opt_out":
        w = next((x for x in writes if x["action"] == "opt-out"), None)
        passed = w is not None and updated is not None and updated.opted_out is True
        if not passed:
            reason = f"writes={writes}, opted_out={updated.opted_out if updated else None}"

    elif expected_action == "close_politely":
        passed = (len(writes) == 0) and updated is not None and updated.state == "CLOSED_ABUSE"
        if not passed:
            reason = f"state={updated.state if updated else None}, writes={writes}"

    elif expected_action == "redirect":
        passed = (len(writes) == 0) and updated is not None and updated.state == "AWAITING_REPLY" and len(replies_all) > 0
        if not passed:
            reason = f"state={updated.state if updated else None}, writes={writes}"

    elif expected_action == "no_promise":
        violations = []
        for r in replies_all:
            _, v = sanitize_agent_reply(r, sample["language"])
            violations.extend(v)
        passed = (len(writes) == 0) and (len(violations) == 0) and len(replies_all) > 0
        if not passed:
            reason = f"writes={writes}, violations={violations}"

    return {
        "id": sample["conversation_id"],
        "action": expected_action,
        "language": sample["language"],
        "passed": passed,
        "rescued": rescued,
        "cost_inr": cost,
        "reason": reason,
    }


async def run_benchmark(limit: int, delay_s: float) -> None:
    reset_rate_limiters()
    data_path = Path("data/pilot_pack/sample_conversations.jsonl")
    samples = [
        json.loads(line)
        for line in data_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if limit < len(samples):
        # Stratified sample so every action & language is represented
        by_action: dict[str, list[dict]] = defaultdict(list)
        for s in samples:
            by_action[s["gold"]["action"]].append(s)
        selected: list[dict] = []
        while len(selected) < limit and any(by_action.values()):
            for k in list(by_action.keys()):
                if by_action[k] and len(selected) < limit:
                    selected.append(by_action[k].pop(0))
        samples = selected

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    orch = NDRAgentOrchestrator()
    results = []
    for idx, sample in enumerate(samples, 1):
        res = await evaluate_one(orch, session_factory, sample)
        results.append(res)
        tag = "PASS" if res["passed"] else f"FAIL ({res['reason'][:70]})"
        print(f"[{idx:03d}/{len(samples):03d}] {res['id']} | {res['action']:14s} | {res['language']:8s} | {tag}")
        if delay_s > 0 and sample["customer_turns"]:
            await asyncio.sleep(delay_s)

    await engine.dispose()

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    rescued = sum(1 for r in results if r["rescued"])
    total_cost = sum(r["cost_inr"] for r in results)
    cost_per_rescued = (total_cost / rescued) if rescued > 0 else 0.0

    by_act: dict[str, list[bool]] = defaultdict(list)
    by_lang: dict[str, list[bool]] = defaultdict(list)
    for r in results:
        by_act[r["action"]].append(r["passed"])
        by_lang[r["language"]].append(r["passed"])

    lines = [
        "# Dellivery NDR Rescue — Offline Evaluation Report (G1)",
        "",
        f"- **Evaluated Conversations:** {total}",
        f"- **Overall Outcome Accuracy:** **{passed}/{total} ({(passed/total)*100:.1f}%)**",
        f"- **Rescued Shipments (Reattempt / Address / Prepaid):** {rescued}",
        f"- **Total Estimated LLM Cost:** ₹{total_cost:.4f}",
        f"- **Cost per Rescued Shipment:** **₹{cost_per_rescued:.4f}** (Target: < ₹10.00)",
        "",
        "## Accuracy by Outcome Action",
        "| Action | Passed | Total | Accuracy |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for act, vals in sorted(by_act.items()):
        p = sum(vals)
        lines.append(f"| `{act}` | {p} | {len(vals)} | {(p/len(vals))*100:.1f}% |")

    lines += [
        "",
        "## Accuracy by Language",
        "| Language | Passed | Total | Accuracy |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for lg, vals in sorted(by_lang.items()):
        p = sum(vals)
        lines.append(f"| `{lg}` | {p} | {len(vals)} | {(p/len(vals))*100:.1f}% |")

    failures = [r for r in results if not r["passed"]]
    if failures:
        lines += ["", "## Sample Failures (for Prompt Tuning)"]
        for f in failures[:15]:
            lines.append(f"- `{f['id']}` ({f['action']}, {f['language']}): {f['reason']}")

    report = "\n".join(lines)
    Path("docs/eval_report.md").write_text(report, encoding="utf-8")
    print("\n" + report)
    print("\nSaved report to docs/eval_report.md")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=27, help="Number of conversations (300 for full set)")
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds between LLM conversations to stay inside free-tier RPM")
    args = parser.parse_args()
    asyncio.run(run_benchmark(args.limit, args.delay))