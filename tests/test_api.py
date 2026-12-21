"""API tests for POST /index and GET /health."""

from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app, get_indexer
from app.repo_loader import RepoCloneError


class _StubIndexer:
    def __init__(self) -> None:
        self.calls: list[tuple[str, list]] = []

    def replace_namespace(self, namespace: str, chunks: list) -> int:
        self.calls.append((namespace, chunks))
        return len(chunks)


def test_health_endpoint() -> None:
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_index_rejects_invalid_url() -> None:
    client = TestClient(app)
    res = client.post("/index", json={"repo_url": "http://github.com/owner/repo"})
    assert res.status_code == 400


def test_index_success_with_mocked_clone_and_pinecone(monkeypatch) -> None:
    stub_indexer = _StubIndexer()
    app.dependency_overrides[get_indexer] = lambda: stub_indexer

    def fake_shallow_clone(clone_url: str, target_dir: Path, timeout_seconds: int = 120) -> None:
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / "hello.py").write_text("print('hi')\n", encoding="utf-8")
        (target_dir / ".env").write_text("SECRET=abc\n", encoding="utf-8")

    monkeypatch.setattr("app.main.shallow_clone_repo", fake_shallow_clone)

    try:
        client = TestClient(app)
        res = client.post("/index", json={"repo_url": "https://github.com/Octocat/Hello-World"})
        assert res.status_code == 200
        body = res.json()
        assert body["repo"] == "Octocat/Hello-World"
        assert body["namespace"] == "octocat/hello-world"
        assert body["files_indexed"] == 1
        assert body["chunks_upserted"] == 1
        assert body["skipped"]["secrets"] == 1
        assert len(stub_indexer.calls) == 1
        assert stub_indexer.calls[0][0] == "octocat/hello-world"
    finally:
        app.dependency_overrides.clear()


def test_index_returns_400_when_clone_fails(monkeypatch) -> None:
    app.dependency_overrides[get_indexer] = lambda: _StubIndexer()

    def failing_clone(clone_url: str, target_dir: Path, timeout_seconds: int = 120) -> None:
        raise RepoCloneError("Repository not found or private")

    monkeypatch.setattr("app.main.shallow_clone_repo", failing_clone)

    try:
        client = TestClient(app)
        res = client.post("/index", json={"repo_url": "https://github.com/octocat/private-repo"})
        assert res.status_code == 400
        assert "Repository not found or private" in res.json()["detail"]
    finally:
        app.dependency_overrides.clear()
