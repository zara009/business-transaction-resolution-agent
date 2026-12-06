"""CLI & server entrypoint for Business Transaction Resolution Agent v1.0."""

from __future__ import annotations

import argparse
import json

from app.agent.graph import process_approval, submit_dispute_input
from app.db.database import init_db
from app.db.seed import seed_database
from sample_data.generate_fixtures import generate_all_fixtures


def run_cli_demo() -> None:
    """Run all 5 hackathon scenarios in sequence and print concise structured results."""
    init_db()
    seed_database(force_reset=True)
    fixtures = generate_all_fixtures()

    print("\n=== Case 1: Tamil Voice Note Shortage (INV-1024 -> Murugan · SUPPLY) ===")
    d1 = submit_dispute_input(
        input_format="audio",
        submitted_by="buyer",
        file_path=fixtures["tamil_voice_note"],
        vendor_id="VND-ABC",
        contact_id="CNT-ABC-SUPPLY",
    )
    print(json.dumps({"id": d1["id"], "status": d1["status"], "routed_contact": d1["routed_contact"], "findings": d1["findings"]}, indent=2, ensure_ascii=False))
    d1_approved = process_approval(d1["id"], decision="approve", approver_name="Karthik (Shopkeeper)")
    print("After approval:", d1_approved["status"], "verification:", d1_approved["verification_status"])

    print("\n=== Case 2: Misspelled Product Name in WhatsApp ('Magi family pak') ===")
    d2 = submit_dispute_input(
        input_format="text",
        submitted_by="buyer",
        raw_input="Hi ABC Distributors, Sri Stores here. Ordered 12 Magi family pak boxes on INV-1025, only 9 delivered.",
        vendor_id="VND-ABC",
        contact_id="CNT-ABC-SUPPLY",
    )
    print(json.dumps({"id": d2["id"], "sku": d2["product_sku"], "confidence": d2["match_confidence"], "status": d2["status"]}, indent=2))

    print("\n=== Case 3: Duplicate UPI Payment (INV-1026 -> Anitha · ACCOUNTS) ===")
    d3 = submit_dispute_input(
        input_format="text",
        submitted_by="buyer",
        raw_input="Sri Stores paid INV-1026 Aashirvaad Atta Rs 2400 twice via UPI.",
        vendor_id="VND-KAV",
        contact_id="CNT-KAV-ACCTS",
    )
    print(json.dumps({"id": d3["id"], "category": d3["category"], "routed_contact": d3["routed_contact"], "status": d3["status"]}, indent=2))

    print("\n=== Case 4: Unreadable Blurry Delivery Receipt ===")
    d4 = submit_dispute_input(
        input_format="image",
        submitted_by="buyer",
        file_path=fixtures["unreadable_receipt_image"],
        vendor_id="VND-KAV",
        contact_id="CNT-KAV-SUPPLY",
    )
    print(json.dumps({"id": d4["id"], "status": d4["status"], "clarification": d4["clarification_question"]}, indent=2, ensure_ascii=False))

    print("\n=== Case 5: Two-Sided Vendor Counter-Evidence Escalation ===")
    d5_start = submit_dispute_input(
        input_format="image",
        submitted_by="buyer",
        file_path=fixtures["clear_receipt_image"],
        raw_input="Sri Stores reporting shortage on INV-1024",
        vendor_id="VND-ABC",
        contact_id="CNT-ABC-SUPPLY",
    )
    d5_conflict = submit_dispute_input(
        dispute_id=d5_start["id"],
        input_format="text",
        submitted_by="supplier",
        raw_input="Murugan (ABC Supply) disputes claim: for INV-1024 we delivered 10 boxes and got full signature.",
        vendor_id="VND-ABC",
        contact_id="CNT-ABC-SUPPLY",
    )
    print(json.dumps({"id": d5_conflict["id"], "status": d5_conflict["status"], "conflict": d5_conflict["findings"].get("has_conflicting_evidence")}, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Business Transaction Resolution Agent v1.0")
    parser.add_argument("command", nargs="?", default="serve", choices=["serve", "demo", "seed"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    if args.command == "seed":
        init_db()
        print(seed_database(force_reset=True))
        print(generate_all_fixtures())
    elif args.command == "demo":
        run_cli_demo()
    else:
        from app.intelligence.scheduler import start_periodic_scheduler
        from app.web.server import app

        start_periodic_scheduler(interval_seconds=90)
        app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
