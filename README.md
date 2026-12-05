**Workflow:** SMB buyers, suppliers, and operations teams today manually reconcile WhatsApp complaints, PDF invoices, paper delivery slips, and UPI payment records across scattered chats and spreadsheets whenever goods are short, damaged, misbilled, or double-paid. This agent automates the full two-sided dispute investigation from intake to verified resolution.
**Input:** Multilingual (Tamil, Tanglish, and English) WhatsApp text messages, voice notes (`.wav`/`.mp3`/`.ogg`), photographed delivery receipts/damage images (`.png`/`.jpg`), and PDF invoices/purchase orders.
**Action:** Extracts structured transaction fields, matches messy/misspelled product names and references to PO/Invoice/Delivery/Payment records with confidence scores, evaluates supplier agreement rules, runs a guard check on outgoing Tamil/English messages, holds money-committing actions (Credit Note, Replacement Order, Refund Hold) for human approval, and executes approved actions via Mock Business APIs.
**Proof:** Produces structured JSON findings alongside bilingual messages, verifies evidence + approval + mock API external reference (`CN-`, `REP-`, `RFD-`) before closing a dispute, logs every LangGraph & SIE step in an immutable `AuditLog`, and passes automated tests across all 5 hackathon scenarios.

Superlinked has permission to republish this project as an example.

---

# Business Transaction Resolution Agent (Infer-a-Thon 2026 · Track 1)

Two-sided, multilingual (**Tamil & English**) agentic AI platform built with **Superlinked Inference Engine (SIE)**, **LangGraph**, **LangChain**, **SQLAlchemy (SQLite)**, **RapidOCR (ONNX)**, **PyMuPDF**, and **Flask**.

## Superlinked SIE Models Used & Where

Every core pipeline stage integrates real **Superlinked Inference Engine (SIE)** primitives in [app/sie/sie_client.py](app/sie/sie_client.py) (supporting both **SIE Serverless** at `https://api.superlinked.com` via `SIE_API_KEY`, self-hosted `sie-server` at `http://localhost:8080`, `sie-sdk` on Python 3.12+, and direct REST API on Python 3.11+):

| SIE Primitive | Endpoint / SDK Call | Model Used | Where Called in Code | Purpose |
|---|---|---|---|---|
| `extract()` | `POST /v1/extract/urchade%2Fgliner_multi-v2.1` | `urchade/gliner_multi-v2.1` | [app/sie/extractor.py](app/sie/extractor.py) (`extract_transaction_entities`) | Zero-shot multilingual entity extraction (party names, product mentions, refs) from messy WhatsApp, OCR, and PDF text |
| `extract()` (Decide) | `POST /v1/extract/fastino%2FGLiNER2.5-Decide` | `fastino/GLiNER2.5-Decide` | [app/sie/sie_client.py](app/sie/sie_client.py) (`classify_dispute`) via [app/sie/extractor.py](app/sie/extractor.py) | Zero-shot dispute classification across 8 B2B dispute categories |
| `encode()` | `POST /v1/encode/BAAI%2Fbge-m3` | `BAAI/bge-m3` | [app/sie/matcher.py](app/sie/matcher.py) (`match_product`) | Multilingual dense embeddings for matching messy/Tamil product names (`"Magi family pak"`, `"மேகி"`) to canonical SKUs |
| `score()` | `POST /v1/score/BAAI%2Fbge-reranker-v2-m3` | `BAAI/bge-reranker-v2-m3` | [app/sie/matcher.py](app/sie/matcher.py) (`match_product`) | Cross-encoder reranking of product catalogue aliases for calibrated confidence scoring |
| `extract()` (Guard) | `POST /v1/extract/fastino%2FGLiNER2.5-Decide` | `fastino/GLiNER2.5-Decide` | [app/agent/nodes.py](app/agent/nodes.py) (`communicate_node` -> `sie_client.guard_message`) | Safety & tone guard checking every outgoing buyer/supplier message before dispatch |

*Local Fallback Resilience:* When `SIE_API_KEY` is not set or a local `sie-server` is offline, the agent seamlessly falls back to local `RapidFuzz` + character n-gram TF-IDF + Tamil domain glossing + local policy guard so the app remains runnable offline on a CPU laptop.

## What Already Exists & Why This Agent Is Different

- **Closest existing tools:** Accounting/invoicing tools (**Zoho Books**, **TallyPrime**), helpdesks (**Freshdesk**), and payment dispute portals (**Razorpay Disputes**).
- **What this agent handles that they don't:** Existing SMB tools require clean structured forms in English and single-sided tickets. They cannot ingest a **Tamil voice note**, a **blurry handwritten delivery slip**, or a **misspelled Tanglish WhatsApp message**, cross-link heterogeneous references (`Maggi 12 pcs` ↔ `MAGGI FAMILY PACK` ↔ `Maggi carton`), refuse to guess when an image is unreadable, and mediate **two-sided counter-evidence** between buyer and supplier before requesting human approval.

## Architecture

1. **Smart Intake (`app/sie/`)**: Text (`language.py`), Image OCR + sharpness check (`ocr.py`), PDF + OCR fallback (`pdf_reader.py`), Audio normalization (`audio.py`), and SIE `extract` + local LLM/regex (`extractor.py`).
2. **Transaction Intelligence (`app/sie/matcher.py`)**: SIE `encode` + `score` + `RapidFuzz` + TF-IDF matching with confidence thresholds; links POs, Invoices, Deliveries, and UPI Payments in SQLite.
3. **LangGraph Investigation Engine (`app/agent/`)**: Stateful `StateGraph` (`intake -> match_records -> [clarify | investigate -> evaluate_rules -> propose_resolution] -> communicate`) with Supplier Agreement rules (`rules.py`) and two-sided conflict escalation.
4. **Action, Guard & Verification (`app/actions/mock_apis.py`)**: SIE message guard before sending bilingual responses, Human-in-the-Loop approval gate (`AWAITING_APPROVAL`), Mock Business API execution, verification checks, and `AuditLog`.

## Quickstart

### 1. Configure Superlinked SIE (Recommended for Live SIE Serverless)
Copy `.env.example` to `.env` and add your free `$20` credit API key from `https://console.superlinked.com`:
```powershell
copy .env.example .env
# Edit .env and set SIE_API_KEY=sk-sie-...
```
*(Or run open-source SIE locally with Docker: `docker run -p 8080:8080 ghcr.io/superlinked/sie-server:latest-cpu-default` and set `SIE_BASE_URL=http://localhost:8080`.)*

Optional local open-source LLM via Ollama:
```powershell
ollama pull qwen2.5:3b
```

### 2. Run the Web Dashboard
```powershell
python run.py serve
```
Open `http://127.0.0.1:5000` to run all 5 hackathon scenarios (`Case 1`–`Case 5`), inspect structured JSON outputs, approve/reject resolutions, or upload your own PDFs, images, and Tamil/English messages.

### 3. Run the 5-Scenario CLI Demo & Automated Tests
```powershell
python run.py demo
python -m unittest discover -s tests -v
```
