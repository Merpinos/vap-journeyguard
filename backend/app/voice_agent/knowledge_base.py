import asyncio
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

import httpx

from app.journeyguard.config import settings

_KB_PATH = Path(__file__).resolve().parent / "data" / "hospital_knowledge.json"
_CACHE_DIR = Path(__file__).resolve().parents[2] / ".cache"
_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


class HospitalKnowledgeBase:
    """
    Grounded retrieval over approved hospital policy, doctor, lab, and preparation documents.
    Uses OpenAI `text-embedding-3-small` when configured, with deterministic lexical fallback.
    """

    def __init__(self, kb_path: Path | None = None) -> None:
        path = kb_path or _KB_PATH
        self.docs: list[dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))
        self._doc_embeddings: dict[str, list[float]] = {}
        self._http: httpx.AsyncClient | None = None
        self._http_loop: asyncio.AbstractEventLoop | None = None
        self._corpus = [f"{d['title']}\n{d['content']}" for d in self.docs]
        digest = hashlib.sha256(
            (settings.OPENAI_EMBEDDING_MODEL + "\n" + "\n---\n".join(self._corpus)).encode("utf-8")
        ).hexdigest()[:16]
        self._cache_path = _CACHE_DIR / f"kb_embeddings_{digest}.json"

    def _load_cached_embeddings(self) -> bool:
        try:
            cached = json.loads(self._cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if all(d["doc_id"] in cached for d in self.docs):
            self._doc_embeddings = {d["doc_id"]: cached[d["doc_id"]] for d in self.docs}
            return True
        return False

    async def _ensure_doc_embeddings(self) -> bool:
        if len(self._doc_embeddings) == len(self.docs):
            return True
        if self._load_cached_embeddings():
            return True
        vecs = await self._embed_batch(self._corpus)
        if not vecs or len(vecs) != len(self.docs):
            return False
        self._doc_embeddings = {d["doc_id"]: v for d, v in zip(self.docs, vecs)}
        try:
            _CACHE_DIR.mkdir(parents=True, exist_ok=True)
            self._cache_path.write_text(json.dumps(self._doc_embeddings), encoding="utf-8")
        except OSError:
            pass
        return True

    async def warm(self) -> None:
        """Load or compute document embeddings ahead of the first caller question."""
        if settings.OPENAI_API_KEY:
            await self._ensure_doc_embeddings()

    def _get_http(self) -> httpx.AsyncClient:
        # Reuse one keep-alive connection per event loop: a fresh client per query costs a TLS handshake.
        loop = asyncio.get_running_loop()
        if self._http is None or self._http.is_closed or self._http_loop is not loop:
            self._http = httpx.AsyncClient(timeout=12.0)
            self._http_loop = loop
        return self._http

    async def _embed_batch(self, texts: list[str]) -> list[list[float]] | None:
        if not settings.OPENAI_API_KEY:
            return None
        try:
            resp = await self._get_http().post(
                f"{settings.OPENAI_BASE_URL.rstrip('/')}/embeddings",
                headers={
                    "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": settings.OPENAI_EMBEDDING_MODEL,
                    "input": texts,
                },
            )
            if resp.status_code != 200:
                return None
            data = resp.json().get("data") or []
            return [list(item["embedding"]) for item in sorted(data, key=lambda x: x["index"])]
        except Exception:
            return None

    def _lexical_search(self, query: str, top_k: int) -> list[dict[str, Any]]:
        q_tokens = set(_TOKEN_RE.findall(query.lower()))
        # Hinglish keyword bridges for offline lexical matching
        hinglish_hints = {
            "khali": "fasting",
            "pet": "fasting",
            "khaana": "fasting",
            "dawa": "medication",
            "dawai": "medication",
            "report": "cbc",
            "appointment": "reschedule",
            "samay": "hours",
            "kab": "hours",
            "emergency": "emergency",
            "seene": "chest",
            "dard": "pain",
            "cardiology": "cardiology",
            "patel": "patel",
            "wheelchair": "wheelchair",
            "insurance": "insurance",
            "tpa": "tpa",
            "passport": "passport",
        }
        expanded = set(q_tokens)
        for t in q_tokens:
            if t in hinglish_hints:
                expanded.add(hinglish_hints[t])

        scored: list[tuple[float, dict[str, str]]] = []
        for doc in self.docs:
            hay = f"{doc['title']} {doc['category']} {doc['content']}".lower()
            doc_tokens = set(_TOKEN_RE.findall(hay))
            overlap = len(expanded & doc_tokens)
            title_bonus = sum(1.5 for t in expanded if t in doc["title"].lower())
            score = overlap + title_bonus
            if score > 0:
                scored.append((round(score / max(len(expanded), 1), 4), doc))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [{**doc, "score": score} for score, doc in scored[:top_k]]

    async def search(self, query: str, *, top_k: int = 3) -> list[dict[str, Any]]:
        if not query or not query.strip():
            return []

        if settings.OPENAI_API_KEY:
            if await self._ensure_doc_embeddings():
                q_vecs = await self._embed_batch([query.strip()])
                if q_vecs:
                    qv = q_vecs[0]
                    ranked = []
                    for d in self.docs:
                        sim = _cosine_similarity(qv, self._doc_embeddings[d["doc_id"]])
                        ranked.append((round(sim, 4), d))
                    ranked.sort(key=lambda pair: pair[0], reverse=True)
                    return [
                        {**doc, "score": score}
                        for score, doc in ranked[:top_k]
                        if score >= 0.20
                    ]

        return self._lexical_search(query, top_k=top_k)
