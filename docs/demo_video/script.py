"""TrustFlow AI demo video script: one entry per narration beat.

`say` is what the computer voice speaks (spelled for clear pronunciation).
`caption` is the on-screen subtitle. `visual` describes what happens on screen.
Run `python docs/demo_video/script.py` to regenerate script.md.
"""

from __future__ import annotations

from pathlib import Path

BEATS: list[dict] = [
    # ---------------- Scene 1: Sign in ----------------
    {
        "key": "s1_intro", "scene": "1. Sign in",
        "say": "This is TrustFlow A.I., a transaction agent that helps shopkeepers catch supplier mistakes before they pay.",
        "caption": "TrustFlow AI helps shopkeepers catch supplier mistakes before they pay.",
        "visual": "Sign-in page. The cursor moves to Username and types \"karthick\".",
    },
    {
        "key": "s1_login", "scene": "1. Sign in",
        "say": "We sign in as Karthik, who runs Sri Stores and buys from three suppliers.",
        "caption": "Signing in as Karthik, owner of Sri Stores.",
        "visual": "Types the password \"test\", clicks Sign in, and the dashboard loads.",
    },
    # ---------------- Scene 2: WhatsApp channel ----------------
    {
        "key": "s2_whatsapp", "scene": "2. Orders arrive on WhatsApp",
        "say": "Karthik's business runs on WhatsApp. Orders, invoices, delivery slips and payment screenshots all arrive as chat messages.",
        "caption": "Orders, invoices, delivery slips and payments all arrive on WhatsApp.",
        "visual": "A WhatsApp-style phone view of the Kaveri FMCG chat opens. The order, invoice PDF and photos appear one by one.",
    },
    {
        "key": "s2_languages", "scene": "2. Orders arrive on WhatsApp",
        "say": "TrustFlow A.I. reads every one of them, in English, Tamil or Tanglish, including voice notes.",
        "caption": "TrustFlow AI reads English, Tamil and Tanglish, including voice notes.",
        "visual": "A Tamil voice note bubble appears. The cursor hovers the play button. The phone closes.",
    },
    # ---------------- Scene 3: Overview ----------------
    {
        "key": "s3_overview", "scene": "3. Proactive dashboard",
        "say": "Nobody has asked a question yet. TrustFlow A.I. has already compared every purchase order, supplier confirmation, goods receipt, invoice and payment.",
        "caption": "Without being asked, it compares every PO, supplier order, goods receipt, invoice and payment.",
        "visual": "Overview dashboard. The cursor moves across the KPI cards.",
    },
    {
        "key": "s3_findings", "scene": "3. Proactive dashboard",
        "say": "It found fourteen issues across nine transactions, each with the rupee amount at risk.",
        "caption": "14 issues found across 9 transactions, each with the ₹ amount at risk.",
        "visual": "The \"open findings\" banner is highlighted. The page scrolls to the findings table.",
    },
    {
        "key": "s3_evidence", "scene": "3. Proactive dashboard",
        "say": "Every finding shows what was expected, what actually happened, and what to do next.",
        "caption": "Each finding shows expected vs actual, and the recommended next step.",
        "visual": "The Expected vs Actual column of a finding is highlighted.",
    },
    # ---------------- Scene 4: AI Insights ----------------
    {
        "key": "s4_wrong", "scene": "4. What it caught",
        "say": "On the A.I. Insights page, Kaveri delivered Tata Salt when Karthik ordered Parlay G biscuits. That puts two thousand, one hundred and sixty rupees at risk.",
        "caption": "Wrong product: Tata Salt delivered instead of Parle-G. ₹2,160 at risk.",
        "visual": "Clicks AI Insights. The wrong-product finding for INV-1030 is highlighted.",
    },
    {
        "key": "s4_price", "scene": "4. What it caught",
        "say": "Surya Dairy's invoice charges two hundred and five rupees a crate, against an agreed one hundred and eighty.",
        "caption": "Price change: ₹205 a crate billed vs ₹180 agreed on the PO.",
        "visual": "Scrolls to the INV-1028 unit price overcharge finding and highlights it.",
    },
    {
        "key": "s4_duplicate", "scene": "4. What it caught",
        "say": "And invoice ten twenty six was paid twice over U.P.I.",
        "caption": "Duplicate payment: INV-1026 paid twice over UPI.",
        "visual": "Scrolls to the duplicate payment finding PAY-903B and highlights it.",
    },
    # ---------------- Scene 5: Copilot ----------------
    {
        "key": "s5_open", "scene": "5. Ask the AI Copilot",
        "say": "Karthik can question any finding with the A.I. Copilot.",
        "caption": "Any finding can be questioned in the AI Copilot.",
        "visual": "The cursor clicks the AI Copilot button and the chat panel opens.",
    },
    {
        "key": "s5_ask", "scene": "5. Ask the AI Copilot",
        "say": "He asks why invoice ten twenty eight was flagged, and what he should do.",
        "caption": "\"Why is INV-1028 flagged? What should I do?\"",
        "visual": "Types the question and presses Send.",
    },
    {
        "key": "s5_answer", "scene": "5. Ask the AI Copilot",
        "say": "The Copilot answers from the real records: no goods receipt yet, a thirteen point nine percent overcharge, and a payment due soon. It also offers the next steps.",
        "caption": "Answered from real records: missing GRN, 13.9% overcharge, payment due soon.",
        "visual": "The answer appears. The cursor moves over the suggested action buttons.",
    },
    # ---------------- Scene 6: Voice note dispute ----------------
    {
        "key": "s6_voice", "scene": "6. A Tamil voice note becomes a dispute",
        "say": "Now a real complaint arrives as a Tamil voice note to Kaveri.",
        "caption": "A Tamil voice note complaint arrives for Kaveri FMCG.",
        "visual": "Closes the Copilot, opens Disputes and clicks the Kaveri voice note.",
    },
    {
        "key": "s6_whisper", "scene": "6. A Tamil voice note becomes a dispute",
        "say": "Superlinked S.I.E.'s Whisper model transcribes it, even though it mishears some words.",
        "caption": "SIE Whisper transcribes the Tamil audio, even with misheard words.",
        "visual": "The dispute opens. The Tamil transcript in the evidence block is highlighted.",
    },
    {
        "key": "s6_match", "scene": "6. A Tamil voice note becomes a dispute",
        "say": "S.I.E. extract finds the invoice, the vendor and the claim. S.I.E. encode and score match the misheard names to Parlay G and Tata Salt.",
        "caption": "SIE extract + encode + score: ordered Parle-G, received Tata Salt.",
        "visual": "The AI findings line \"Ordered Parle-G ..., but received Tata Salt ...\" is highlighted.",
    },
    {
        "key": "s6_route", "scene": "6. A Tamil voice note becomes a dispute",
        "say": "TrustFlow A.I. opens a wrong product dispute for two thousand, one hundred and sixty rupees, and routes it to Kaveri's supply contact.",
        "caption": "Wrong-product dispute, ₹2,160, routed to Kaveri's supply contact.",
        "visual": "The recommended resolution is highlighted.",
    },
    # ---------------- Scene 7: Human approval ----------------
    {
        "key": "s7_approve", "scene": "7. Human approval",
        "say": "Nothing that moves money happens on its own. Karthik reviews the case and approves a replacement order.",
        "caption": "Nothing that moves money runs automatically. Karthik approves a replacement.",
        "visual": "Scrolls to the Human Approval Gate and clicks Approve Replacement.",
    },
    {
        "key": "s7_done", "scene": "7. Human approval",
        "say": "The action runs through the supplier A.P.I., the case is resolved, and every step is saved in the audit log.",
        "caption": "Replacement order created via the supplier API. Every step is in the audit log.",
        "visual": "A callout shows the REP- reference and audit log count. The status shows Resolved.",
    },
    # ---------------- Scene 8: Close ----------------
    {
        "key": "s8_close", "scene": "8. Close",
        "say": "TrustFlow A.I. Seven Superlinked S.I.E. models read, match and check every transaction, so shopkeepers find the problem before they pay.",
        "caption": "TrustFlow AI: find the problem before you pay.",
        "visual": "End card: TrustFlow AI, the seven SIE models, and the demo sign-in.",
    },
]


def write_markdown(path: Path) -> None:
    lines = [
        "# TrustFlow AI: Demo Video Script",
        "",
        "Target length: about 3 minutes. Narration: Windows computer voice (Microsoft Zira).",
        "Captions are burned into the video so it also works without sound.",
        "",
    ]
    current = None
    for b in BEATS:
        if b["scene"] != current:
            current = b["scene"]
            lines += [f"## {current}", ""]
        lines += [
            f"**On screen:** {b['visual']}",
            "",
            f"> {b['caption']}",
            "",
            f"Narration: \"{b['say'].replace('A.I.', 'AI').replace('S.I.E.', 'SIE').replace('U.P.I.', 'UPI').replace('A.P.I.', 'API').replace('Parlay G', 'Parle-G')}\"",
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "script.md"
    write_markdown(out)
    words = sum(len(b["say"].split()) for b in BEATS)
    print(f"Wrote {out} ({len(BEATS)} beats, {words} narration words, about {words / 2.45:.0f}s of speech)")
