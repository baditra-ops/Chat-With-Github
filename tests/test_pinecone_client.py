"""Tests for Pinecone integrated-embedding batching and namespace replacement."""

from types import SimpleNamespace
import pytest

from app.chunker import CodeChunk
from app.config import Settings
from app.pinecone_client import (
    PineconeIndexer,
    PineconeNamespaceNotFoundError,
    RetrievedChunk,
)


class _FakeNotFoundError(Exception):
    status = 404


class _FakeDocumentsResource:
    def __init__(self, raise_404_on_delete: bool = False) -> None:
        self.raise_404_on_delete = raise_404_on_delete
        self.deleted_namespaces: list[str] = []
        self.upsert_calls: list[tuple[str, list[dict]]] = []
        self.last_search_kwargs: dict = {}

    def delete(self, delete_all: bool, namespace: str) -> None:
        assert delete_all is True
        if self.raise_404_on_delete:
            raise _FakeNotFoundError("Namespace not found")
        self.deleted_namespaces.append(namespace)

    def upsert(self, namespace: str, documents: list[dict]) -> None:
        self.upsert_calls.append((namespace, documents))

    def search(self, **kwargs):
        self.last_search_kwargs = kwargs
        return SimpleNamespace(
            matches=[
                SimpleNamespace(
                    score=0.92,
                    chunk_text="def hello(): pass",
                    file_path="app/main.py",
                    start_line=1,
                    end_line=5,
                )
            ]
        )


class _FakeIndex:
    def __init__(self, raise_404_on_delete: bool = False) -> None:
        self.documents = _FakeDocumentsResource(raise_404_on_delete=raise_404_on_delete)


class _FakePineconeClient:
    def __init__(self, index: _FakeIndex, has_index_result: bool = True) -> None:
        self._index = index
        self._has_index_result = has_index_result
        self.created_indexes: list[dict] = []

    def has_index(self, name: str) -> bool:
        return self._has_index_result

    def create_index_for_model(self, **kwargs) -> None:
        self.created_indexes.append(kwargs)

    def Index(self, name: str | None = None, host: str | None = None) -> _FakeIndex:
        return self._index


def test_replace_namespace_batches_at_96_and_clears_old_data() -> None:
    fake_index = _FakeIndex()
    fake_pc = _FakePineconeClient(fake_index)
    settings = Settings(pinecone_api_key="test-key", pinecone_batch_size=96)
    indexer = PineconeIndexer(settings=settings, client=fake_pc)

    chunks = [
        CodeChunk(file_path=f"f{i}.py", start_line=1, end_line=10, text=f"code {i}")
        for i in range(200)
    ]

    total = indexer.replace_namespace("owner/repo", chunks)

    assert total == 200
    assert fake_index.documents.deleted_namespaces == ["owner/repo"]
    assert [len(batch) for _, batch in fake_index.documents.upsert_calls] == [96, 96, 8]
    first_record = fake_index.documents.upsert_calls[0][1][0]
    assert first_record["file_path"] == "f0.py"
    assert first_record["start_line"] == 1
    assert first_record["end_line"] == 10
    assert first_record["chunk_text"] == "code 0"


def test_replace_namespace_ignores_404_on_first_index() -> None:
    fake_index = _FakeIndex(raise_404_on_delete=True)
    fake_pc = _FakePineconeClient(fake_index, has_index_result=False)
    settings = Settings(pinecone_api_key="test-key", pinecone_index_name="my-idx")
    indexer = PineconeIndexer(settings=settings, client=fake_pc)

    chunks = [CodeChunk(file_path="app.py", start_line=1, end_line=2, text="a\nb")]
    total = indexer.replace_namespace("owner/repo", chunks)

    assert total == 1
    assert len(fake_pc.created_indexes) == 1
    assert fake_pc.created_indexes[0]["embed"]["field_map"] == {"text": "chunk_text"}


def test_search_namespace_returns_retrieved_chunks() -> None:
    fake_index = _FakeIndex()
    fake_pc = _FakePineconeClient(fake_index, has_index_result=True)
    settings = Settings(pinecone_api_key="test-key", pinecone_index_name="my-idx")
    indexer = PineconeIndexer(settings=settings, client=fake_pc)

    results = indexer.search_namespace("owner/repo", "how does hello work?", top_k=6)

    assert fake_index.documents.last_search_kwargs["namespace"] == "owner/repo"
    assert fake_index.documents.last_search_kwargs["top_k"] == 6
    assert fake_index.documents.last_search_kwargs["score_by"][0].field == "chunk_text"
    assert fake_index.documents.last_search_kwargs["score_by"][0].query == "how does hello work?"
    assert results == [
        RetrievedChunk(
            file_path="app/main.py",
            start_line=1,
            end_line=5,
            text="def hello(): pass",
            score=0.92,
        )
    ]


def test_search_namespace_raises_when_index_missing() -> None:
    fake_index = _FakeIndex()
    fake_pc = _FakePineconeClient(fake_index, has_index_result=False)
    settings = Settings(pinecone_api_key="test-key", pinecone_index_name="missing-idx")
    indexer = PineconeIndexer(settings=settings, client=fake_pc)

    with pytest.raises(PineconeNamespaceNotFoundError, match="does not exist yet"):
        indexer.search_namespace("owner/repo", "question")
