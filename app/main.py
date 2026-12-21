"""FastAPI application exposing the repository indexing endpoint."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request, status
from pydantic import BaseModel

from app.chunker import chunk_files
from app.config import Settings, get_settings
from app.openrouter_client import OpenRouterClient, OpenRouterConfigError, OpenRouterError
from app.pinecone_client import (
    PineconeConfigError,
    PineconeIndexer,
    PineconeNamespaceNotFoundError,
)
from app.rate_limit import SlidingWindowRateLimiter
from app.repo_loader import (
    RepoCloneError,
    RepoTooLargeError,
    load_repo_files,
    safe_temp_dir,
    shallow_clone_repo,
)
from app.validators import InvalidGitHubURLError, parse_github_repo_url

app = FastAPI(
    title="Chat with GitHub Repo — Indexer",
    version="0.1.0",
    description="Indexes public GitHub repositories into Pinecone with integrated embeddings.",
)


class IndexRequest(BaseModel):
    """Request body for indexing a public GitHub repository."""

    repo_url: str


class IndexResponse(BaseModel):
    """Summary returned after indexing a repository."""

    repo: str
    namespace: str
    files_indexed: int
    chunks_upserted: int
    skipped: dict[str, int]


class AskRequest(BaseModel):
    """Request body for asking a question about an indexed repository."""

    repo_url: str
    question: str


class SourceChunk(BaseModel):
    """A retrieved repository chunk cited as a source."""

    file_path: str
    start_line: int
    end_line: int
    score: float | None = None
    text: str


class AskResponse(BaseModel):
    """Grounded answer and cited source chunks returned by POST /ask."""

    repo: str
    namespace: str
    question: str
    answer: str
    sources: list[SourceChunk]


_rate_limiter = SlidingWindowRateLimiter(window_seconds=3600)


def get_rate_limiter() -> SlidingWindowRateLimiter:
    """Dependency provider for the rate limiter (overridable in tests)."""
    return _rate_limiter


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _enforce_rate_limit(
    request: Request,
    limiter: SlidingWindowRateLimiter,
    bucket: str,
    limit: int,
) -> None:
    allowed, retry_after = limiter.check_and_record(bucket, _get_client_ip(request), limit)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded for /{bucket}. Please try again in {retry_after}s.",
            headers={"Retry-After": str(retry_after)},
        )


def get_indexer(settings: Settings = Depends(get_settings)) -> PineconeIndexer:
    """Dependency provider for PineconeIndexer (overridable in tests)."""
    return PineconeIndexer(settings=settings)


def get_llm_client(settings: Settings = Depends(get_settings)) -> OpenRouterClient:
    """Dependency provider for OpenRouterClient (overridable in tests)."""
    return OpenRouterClient(settings=settings)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check."""
    return {"status": "ok"}


@app.post("/index", response_model=IndexResponse)
def index_repository(
    payload: IndexRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    indexer: PineconeIndexer = Depends(get_indexer),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> IndexResponse:
    """Validate, shallow-clone, filter, chunk, and upsert a public GitHub repo."""
    _enforce_rate_limit(request, limiter, "index", settings.rate_limit_index_per_hour)
    try:
        parsed = parse_github_repo_url(payload.repo_url)
    except InvalidGitHubURLError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    try:
        with safe_temp_dir() as tmp_dir:
            clone_dir = tmp_dir / "repo"
            shallow_clone_repo(
                parsed.clone_url,
                clone_dir,
                timeout_seconds=settings.git_clone_timeout_seconds,
            )
            files, stats = load_repo_files(
                clone_dir,
                max_file_size_bytes=settings.max_file_size_bytes,
                max_repo_size_bytes=settings.max_repo_size_bytes,
            )
    except RepoCloneError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except RepoTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc

    chunks = chunk_files(
        files,
        chunk_size=settings.chunk_size_lines,
        overlap=settings.chunk_overlap_lines,
    )

    try:
        upserted = indexer.replace_namespace(parsed.namespace, chunks)
    except PineconeConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return IndexResponse(
        repo=f"{parsed.owner}/{parsed.repo}",
        namespace=parsed.namespace,
        files_indexed=stats.files_read,
        chunks_upserted=upserted,
        skipped={
            "symlinks": stats.skipped_symlinks,
            "too_large": stats.skipped_too_large,
            "secrets": stats.skipped_secrets,
            "lock_files": stats.skipped_lock_files,
            "binary_or_non_utf8": stats.skipped_binary_or_non_utf8,
            "empty": stats.skipped_empty,
        },
    )


@app.post("/ask", response_model=AskResponse)
def ask_repository(
    payload: AskRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    indexer: PineconeIndexer = Depends(get_indexer),
    llm_client: OpenRouterClient = Depends(get_llm_client),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
) -> AskResponse:
    """Retrieve the top 6 chunks for a repo and answer grounded in those chunks only."""
    _enforce_rate_limit(request, limiter, "ask", settings.rate_limit_ask_per_hour)
    try:
        parsed = parse_github_repo_url(payload.repo_url)
    except InvalidGitHubURLError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    question = payload.question.strip()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Question cannot be empty.",
        )

    try:
        chunks = indexer.search_namespace(
            namespace=parsed.namespace,
            query_text=question,
            top_k=settings.ask_top_k,
        )
    except PineconeConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except PineconeNamespaceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    if settings.ask_min_score > 0:
        chunks = [
            c for c in chunks
            if c.score is None or c.score >= settings.ask_min_score
        ]

    if not chunks:
        return AskResponse(
            repo=f"{parsed.owner}/{parsed.repo}",
            namespace=parsed.namespace,
            question=question,
            answer="I could not find the answer in the indexed repository chunks.",
            sources=[],
        )

    try:
        answer = llm_client.answer_question(question=question, chunks=chunks)
    except OpenRouterConfigError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except OpenRouterError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return AskResponse(
        repo=f"{parsed.owner}/{parsed.repo}",
        namespace=parsed.namespace,
        question=question,
        answer=answer,
        sources=[
            SourceChunk(
                file_path=c.file_path,
                start_line=c.start_line,
                end_line=c.end_line,
                score=c.score,
                text=c.text,
            )
            for c in chunks
        ],
    )
