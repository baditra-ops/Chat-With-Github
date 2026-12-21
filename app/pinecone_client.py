"""Pinecone client wrapper for integrated-embedding upserts and namespace replacement."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from pinecone import Pinecone
from pinecone.models.documents.score_by import EmbedQuery

from app.chunker import CodeChunk
from app.config import Settings

try:
    from pinecone.exceptions import NotFoundException
except ImportError:  # pragma: no cover - fallback for older/mocked SDKs
    class NotFoundException(Exception):
        pass


# Keep each upsert_records batch safely below Pinecone's 2 MB request payload limit
MAX_BATCH_PAYLOAD_BYTES = 1_800_000


class PineconeConfigError(ValueError):
    """Raised when required Pinecone configuration is missing."""


class PineconeNamespaceNotFoundError(LookupError):
    """Raised when the target repository index or namespace does not exist."""


@dataclass(frozen=True)
class RetrievedChunk:
    """A chunk returned from Pinecone similarity search."""

    file_path: str
    start_line: int
    end_line: int
    text: str
    score: float | None = None


def _make_record_id(file_path: str, start_line: int, end_line: int) -> str:
    """Build a deterministic record ID within Pinecone's 512-byte ID limit."""
    raw_id = f"{file_path}:{start_line}-{end_line}"
    if len(raw_id.encode("utf-8")) <= 512:
        return raw_id
    path_hash = hashlib.sha256(file_path.encode("utf-8")).hexdigest()[:32]
    return f"{path_hash}:{start_line}-{end_line}"


def _build_record(namespace: str, chunk: CodeChunk) -> dict[str, Any]:
    """Convert a CodeChunk into a Pinecone integrated-embedding record."""
    return {
        "_id": _make_record_id(chunk.file_path, chunk.start_line, chunk.end_line),
        "chunk_text": chunk.text,
        "file_path": chunk.file_path,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "repo": namespace,
    }


def _iter_batches(
    records: list[dict[str, Any]],
    max_records: int,
    max_bytes: int = MAX_BATCH_PAYLOAD_BYTES,
) -> list[list[dict[str, Any]]]:
    """Group records into batches respecting both count and payload-size limits."""
    batches: list[list[dict[str, Any]]] = []
    current_batch: list[dict[str, Any]] = []
    current_bytes = 2  # JSON array brackets "[]"

    for record in records:
        record_bytes = len(json.dumps(record, ensure_ascii=False).encode("utf-8")) + 1
        would_exceed_count = len(current_batch) >= max_records
        would_exceed_bytes = current_batch and (current_bytes + record_bytes > max_bytes)

        if would_exceed_count or would_exceed_bytes:
            batches.append(current_batch)
            current_batch = []
            current_bytes = 2

        current_batch.append(record)
        current_bytes += record_bytes

    if current_batch:
        batches.append(current_batch)

    return batches


class PineconeIndexer:
    """Handles namespace cleanup and batched upserts to a Pinecone integrated index."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._settings = settings
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self._settings.pinecone_api_key:
            raise PineconeConfigError("PINECONE_API_KEY is not set in .env.")
        self._client = Pinecone(api_key=self._settings.pinecone_api_key)
        return self._client

    def _ensure_index(self, pc: Any) -> Any:
        if self._settings.pinecone_index_host:
            return pc.Index(host=self._settings.pinecone_index_host)

        index_name = self._settings.pinecone_index_name
        if not pc.has_index(index_name):
            pc.create_index_for_model(
                name=index_name,
                cloud=self._settings.pinecone_cloud,
                region=self._settings.pinecone_region,
                embed={
                    "model": self._settings.pinecone_embed_model,
                    "field_map": {"text": "chunk_text"},
                },
            )
        return pc.Index(index_name)

    def replace_namespace(self, namespace: str, chunks: list[CodeChunk]) -> int:
        """Delete any existing documents in `namespace`, then upsert `chunks` in batches."""
        pc = self._get_client()
        index = self._ensure_index(pc)

        try:
            index.documents.delete(namespace=namespace, delete_all=True)
        except NotFoundException:
            # First time indexing this repo; namespace does not exist yet.
            pass
        except Exception as exc:
            if getattr(exc, "status", None) != 404:
                raise

        if not chunks:
            return 0

        records = [_build_record(namespace, chunk) for chunk in chunks]
        batches = _iter_batches(records, max_records=self._settings.pinecone_batch_size)

        for batch in batches:
            index.documents.upsert(namespace=namespace, documents=batch)

        return len(records)

    def search_namespace(
        self,
        namespace: str,
        query_text: str,
        top_k: int = 6,
    ) -> list[RetrievedChunk]:
        """Retrieve the top-k most relevant chunks from a repository namespace."""
        pc = self._get_client()

        if self._settings.pinecone_index_host:
            index = pc.Index(host=self._settings.pinecone_index_host)
        else:
            index_name = self._settings.pinecone_index_name
            if not pc.has_index(index_name):
                raise PineconeNamespaceNotFoundError(
                    f"Index '{index_name}' does not exist yet. Please index a repository with POST /index first."
                )
            index = pc.Index(index_name)

        try:
            response = index.documents.search(
                namespace=namespace,
                score_by=[EmbedQuery(field="chunk_text", query=query_text)],
                top_k=top_k,
                include_fields=["chunk_text", "file_path", "start_line", "end_line"],
            )
        except NotFoundException as exc:
            raise PineconeNamespaceNotFoundError(
                f"Repository '{namespace}' has not been indexed yet. Please call POST /index first."
            ) from exc
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                raise PineconeNamespaceNotFoundError(
                    f"Repository '{namespace}' has not been indexed yet. Please call POST /index first."
                ) from exc
            raise

        matches = (
            response.get("matches", [])
            if isinstance(response, dict)
            else getattr(response, "matches", []) or []
        )

        chunks: list[RetrievedChunk] = []
        for doc in matches:
            if isinstance(doc, dict):
                score = doc.get("score")
                text = doc.get("chunk_text", "")
                file_path = doc.get("file_path", "")
                start_line = int(doc.get("start_line", 0))
                end_line = int(doc.get("end_line", 0))
            else:
                score = getattr(doc, "score", None)
                text = getattr(doc, "chunk_text", "") or ""
                file_path = getattr(doc, "file_path", "") or ""
                start_line = int(getattr(doc, "start_line", 0) or 0)
                end_line = int(getattr(doc, "end_line", 0) or 0)

            if file_path and text:
                chunks.append(
                    RetrievedChunk(
                        file_path=file_path,
                        start_line=start_line,
                        end_line=end_line,
                        text=text,
                        score=float(score) if score is not None else None,
                    )
                )

        return chunks
