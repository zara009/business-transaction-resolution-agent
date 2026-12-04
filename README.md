# Business Transaction Resolution Agent (v1.0)

Two-sided, multilingual (**Tamil & English**) agentic AI system for investigating and resolving B2B transaction disputes across messy WhatsApp messages, voice notes, receipt images, and PDF invoices.

Built with **Python**, **LangGraph**, **LangChain**, **SQLAlchemy (SQLite)**, **RapidOCR (ONNX)**, **PyMuPDF**, **RapidFuzz + scikit-learn**, and **Flask**.

## Architecture

1. **Smart Intake (`app/sie/`)**
   - **Text**: English, Tamil (`\u0B80-\u0BFF`), and Tanglish detection + glossary normalization (`app/sie/language.py`).
   - **Images**: Local ONNX OCR via `RapidOCR` + OpenCV Laplacian sharpness & readability scoring (`app/sie/ocr.py`). Unreadable/blurry receipts trigger clarification instead of guessing.
   - **PDFs**: `PyMuPDF` text extraction with automatic `RapidOCR` fallback for scanned PDFs (`app/sie/pdf_reader.py`).
   - **Audio**: `ffmpeg` normalization + local `faster-whisper` / `SpeechRecognition` / fixture transcript support (`app/sie/audio.py`).
   - **Entity Extraction**: Local open-source LLM (`Ollama` via `LangChain`) + deterministic multilingual regex verification (`app/sie/extractor.py`).
2. **Transaction Intelligence (`app/sie/matcher.py`)**
   - Hybrid `RapidFuzz` + character n-gram TF-IDF cosine similarity + Tamil alias matching (+ optional Ollama embeddings) to match messy/misspelled product names (`"Magi family pak"`, `"MAGGI FAMILY PACK"`, `"மேகி"`) with calibrated confidence scores.
   - Links Purchase Orders, Invoices, Delivery Receipts, and UPI/Bank Payments in SQLite.
3. **LangGraph Investigation Engine (`app/agent/`)**
   - `StateGraph` (`app/agent/graph.py`): `intake -> match_records -> [clarify | investigate -> evaluate_rules -> propose_resolution] -> communicate`.
   - Evaluates **Supplier Agreements & Business Rules** (`app/agent/rules.py`).
   - Supports **Two-Sided Disputes**: buyers and suppliers can both submit evidence; conflicting evidence escalates to Operations.
   - Enforces a **Human-in-the-Loop Approval Gate** before executing financial commitments.
4. **Action & Verification Layer (`app/actions/mock_apis.py`)**
   - Executes approved Credit Notes, Replacement Orders, Refund Holds, and bilingual WhatsApp notifications via Mock Business APIs, verifies completion, and writes an immutable `AuditLog`.

## Running on Your Laptop

### 1. (Optional) Connect a Local Open-Source LLM via Ollama
The app runs out-of-the-box with its local NLP + RapidOCR + RapidFuzz/TF-IDF stack. To enable full open-source LLM reasoning with Ollama on your laptop:
```powershell
ollama pull qwen2.5:3b
ollama pull nomic-embed-text
```
Copy `.env.example` to `.env` if you want to customize `OLLAMA_MODEL` or thresholds.

### 2. Start the Web Dashboard
```powershell
python run.py serve
```
Then open `http://127.0.0.1:5000` in your browser to run all 5 hackathon scenarios or upload your own PDFs, images, audio, and Tamil/English messages.

### 3. Run CLI Demo or Automated Tests
```powershell
python run.py demo
pytest -v
```
