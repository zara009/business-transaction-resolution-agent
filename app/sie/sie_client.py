"""Superlinked Inference Engine (SIE) client supporting sie-sdk (Py 3.12+) & SIE REST API (Py 3.11+)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import quote

import numpy as np
import requests

from app.config import settings

try:
    import ormsgpack
except ImportError:
    ormsgpack = None

try:
    from sie_sdk import SIEClient as OfficialSIEClient
    from sie_sdk.types import Item as OfficialSIEItem
except ImportError:
    OfficialSIEClient = None
    OfficialSIEItem = None


@dataclass
class SIEStatus:
    configured: bool
    mode: str  # "sie_sdk" | "sie_rest" | "local_fallback"
    endpoint: str
    reachable: bool
    models: dict[str, str] = field(default_factory=dict)


class SuperlinkedSIEClient:
    """
    Unified Superlinked Inference Engine (SIE) integration calling real SIE primitives:
      - encode()   -> /v1/encode/<model>   (dense embeddings for messy/multilingual matching)
      - score()    -> /v1/score/<model>    (cross-encoder reranking of catalogue candidates)
      - extract()  -> /v1/extract/<model>  (GLiNER entity extraction, classification & message guard)
    Supports both SIE Serverless (https://api.superlinked.com with SIE_API_KEY) and
    self-hosted sie-server (http://localhost:8080).
    """

    def __init__(self) -> None:
        self.base_url = settings.sie_base_url
        self.api_key = settings.sie_api_key
        self.timeout = settings.sie_timeout_seconds
        self._sdk_client = None
        if OfficialSIEClient is not None and self.is_configured():
            try:
                self._sdk_client = OfficialSIEClient(
                    self.base_url,
                    api_key=self.api_key or None,
                )
            except Exception:
                self._sdk_client = None

    def is_local_server(self) -> bool:
        return "localhost" in self.base_url or "127.0.0.1" in self.base_url

    def is_configured(self) -> bool:
        return bool(self.api_key) or self.is_local_server()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _decode_response(self, resp: requests.Response) -> Any:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "msgpack" in ctype and ormsgpack is not None:
            return ormsgpack.unpackb(resp.content)
        return resp.json()

    def _post(self, primitive: str, model: str, payload: dict[str, Any]) -> Optional[dict[str, Any]]:
        if not self.is_configured():
            return None
        encoded_model = quote(model, safe="")
        url = f"{self.base_url}/v1/{primitive}/{encoded_model}"
        try:
            resp = requests.post(
                url,
                json=payload,
                headers=self._headers(),
                timeout=self.timeout,
            )
            if resp.status_code >= 400:
                return None
            data = self._decode_response(resp)
            return data if isinstance(data, dict) else {"data": data}
        except Exception:
            return None

    def health_status(self) -> SIEStatus:
        models = {
            "encode": settings.sie_encode_model,
            "score": settings.sie_score_model,
            "extract": settings.sie_extract_model,
            "classify_and_guard": settings.sie_classify_model,
        }
        if not self.is_configured():
            return SIEStatus(
                configured=False,
                mode="local_fallback",
                endpoint=self.base_url,
                reachable=False,
                models=models,
            )

        reachable = False
        try:
            probe = requests.get(
                f"{self.base_url}/health",
                headers=self._headers(),
                timeout=2.0,
            )
            reachable = probe.status_code < 500
        except Exception:
            reachable = False

        mode = "sie_sdk" if self._sdk_client is not None else "sie_rest"
        if not reachable and self.is_local_server():
            mode = "local_fallback"
        return SIEStatus(
            configured=True,
            mode=mode,
            endpoint=self.base_url,
            reachable=reachable,
            models=models,
        )

    def encode(self, texts: list[str], model: Optional[str] = None) -> Optional[np.ndarray]:
        """Call SIE /v1/encode/<model> to get dense embeddings for candidate matching."""
        if not texts or not self.is_configured():
            return None
        target_model = model or settings.sie_encode_model

        if self._sdk_client is not None and OfficialSIEItem is not None:
            try:
                items = [OfficialSIEItem(text=t) for t in texts]
                res = self._sdk_client.encode(target_model, items)
                vecs = [r["dense"] for r in res if "dense" in r]
                if len(vecs) == len(texts):
                    return np.array(vecs, dtype=np.float32)
            except Exception:
                pass

        data = self._post(
            "encode",
            target_model,
            {"items": [{"text": t} for t in texts]},
        )
        if not data:
            return None
        raw_items = data.get("embeddings") or data.get("results") or data.get("data") or []
        vecs = []
        for item in raw_items:
            if isinstance(item, dict) and "dense" in item:
                vecs.append(item["dense"])
            elif isinstance(item, list):
                vecs.append(item)
        if len(vecs) == len(texts):
            return np.array(vecs, dtype=np.float32)
        return None

    def score(
        self,
        query: str,
        candidates: list[tuple[str, str]],
        model: Optional[str] = None,
    ) -> Optional[dict[str, float]]:
        """Call SIE /v1/score/<model> to cross-encoder rerank candidate records."""
        if not query or not candidates or not self.is_configured():
            return None
        target_model = model or settings.sie_score_model

        if self._sdk_client is not None and OfficialSIEItem is not None:
            try:
                res = self._sdk_client.score(
                    target_model,
                    query=OfficialSIEItem(text=query),
                    items=[OfficialSIEItem(id=cid, text=ctext) for cid, ctext in candidates],
                )
                return {
                    str(s["item_id"]): float(s["score"])
                    for s in (res.get("scores") or [])
                    if "item_id" in s and "score" in s
                }
            except Exception:
                pass

        data = self._post(
            "score",
            target_model,
            {
                "query": {"text": query},
                "items": [{"id": cid, "text": ctext} for cid, ctext in candidates],
            },
        )
        if not data:
            return None
        scores_list = data.get("scores") or []
        parsed = {
            str(s["item_id"]): float(s["score"])
            for s in scores_list
            if isinstance(s, dict) and "item_id" in s and "score" in s
        }
        return parsed or None

    def extract(
        self,
        text: str,
        labels: list[str],
        model: Optional[str] = None,
    ) -> Optional[list[dict[str, Any]]]:
        """Call SIE /v1/extract/<model> (GLiNER) for entity extraction or classification."""
        if not text or not labels or not self.is_configured():
            return None
        target_model = model or settings.sie_extract_model

        if self._sdk_client is not None and OfficialSIEItem is not None:
            try:
                res = self._sdk_client.extract(
                    target_model,
                    OfficialSIEItem(text=text),
                    labels=labels,
                )
                return list(res.get("entities") or [])
            except Exception:
                pass

        data = self._post(
            "extract",
            target_model,
            {"items": [{"id": "doc-0", "text": text}], "labels": labels},
        )
        if not data:
            return None
        entities = data.get("entities")
        if entities is None and isinstance(data.get("results"), list) and data["results"]:
            entities = data["results"][0].get("entities")
        return list(entities) if isinstance(entities, list) else None

    def classify_dispute(self, text: str) -> Optional[tuple[str, float]]:
        """Use SIE Decide model (/v1/extract/fastino/GLiNER2.5-Decide) to classify dispute category."""
        labels = [
            "quantity mismatch shortage",
            "invoice price discrepancy",
            "payment mismatch",
            "duplicate payment",
            "wrong product delivered",
            "damaged goods",
            "missing delivery",
            "supplier counter evidence",
        ]
        label_map = {
            "quantity mismatch shortage": "quantity_mismatch",
            "invoice price discrepancy": "invoice_discrepancy",
            "payment mismatch": "payment_mismatch",
            "duplicate payment": "duplicate_payment",
            "wrong product delivered": "wrong_product",
            "damaged goods": "damaged_goods",
            "missing delivery": "missing_delivery",
            "supplier counter evidence": "supplier_counter_evidence",
        }
        entities = self.extract(text, labels=labels, model=settings.sie_classify_model)
        if not entities:
            return None
        best = max(entities, key=lambda e: float(e.get("score", 0.0)))
        raw_label = str(best.get("label", ""))
        mapped = label_map.get(raw_label)
        if not mapped:
            return None
        return mapped, float(best.get("score", 0.0))

    def guard_message(self, message: str, expected_language: str) -> dict[str, Any]:
        """
        Guard check before any outgoing buyer/supplier message is approved for dispatch:
        - Uses SIE Decide/Guard model (/v1/extract/fastino/GLiNER2.5-Decide) when SIE is active
        - Runs deterministic safety & tone checks (no unverified financial execution claims,
          no abusive/accusatory tone, no leaked internal keys/tokens)
        """
        if not message or not message.strip():
            return {"passed": True, "engine": "empty_skip", "flags": []}

        flags: list[str] = []
        lower = message.lower()
        unsafe_phrases = [
            "money has been transferred",
            "auto-debited",
            "automatically refunded without approval",
            "fraudster",
            "scammer",
            "sk-sie-",
        ]
        for phrase in unsafe_phrases:
            if phrase in lower:
                flags.append(f"GUARD_BLOCKED_PHRASE: {phrase}")

        sie_guard_used = False
        sie_entities = self.extract(
            message,
            labels=[
                "polite neutral business update",
                "accusatory or threatening language",
                "unauthorized financial transfer claim",
            ],
            model=settings.sie_classify_model,
        )
        if sie_entities:
            sie_guard_used = True
            for ent in sie_entities:
                lbl = str(ent.get("label", ""))
                score = float(ent.get("score", 0.0))
                if lbl != "polite neutral business update" and score >= 0.70:
                    flags.append(f"SIE_GUARD_FLAG: {lbl} ({score:.2f})")

        return {
            "passed": len(flags) == 0,
            "engine": "sie_guard+policy" if sie_guard_used else "local_policy_guard",
            "expected_language": expected_language,
            "flags": flags,
        }


sie_client = SuperlinkedSIEClient()
