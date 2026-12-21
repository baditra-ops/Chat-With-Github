"""Line-based overlapping code/text chunking."""

from __future__ import annotations

from dataclasses import dataclass

from app.repo_loader import RepoFile


@dataclass(frozen=True)
class CodeChunk:
    """A contiguous slice of lines from a repository file."""

    file_path: str
    start_line: int  # 1-based inclusive
    end_line: int    # 1-based inclusive
    text: str


def chunk_file(
    repo_file: RepoFile,
    chunk_size: int = 60,
    overlap: int = 10,
) -> list[CodeChunk]:
    """Split a file into overlapping line chunks, preserving path and 1-based line numbers."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be >= 0 and < chunk_size.")

    lines = repo_file.content.splitlines()
    if not lines:
        return []

    step = chunk_size - overlap
    chunks: list[CodeChunk] = []

    start = 0
    total_lines = len(lines)
    while start < total_lines:
        end = min(start + chunk_size, total_lines)
        chunk_text = "\n".join(lines[start:end])

        if chunk_text.strip():
            chunks.append(
                CodeChunk(
                    file_path=repo_file.path,
                    start_line=start + 1,
                    end_line=end,
                    text=chunk_text,
                )
            )

        if end >= total_lines:
            break
        start += step

    return chunks


def chunk_files(
    repo_files: list[RepoFile],
    chunk_size: int = 60,
    overlap: int = 10,
) -> list[CodeChunk]:
    """Chunk all repository files into a flat list of CodeChunk objects."""
    all_chunks: list[CodeChunk] = []
    for repo_file in repo_files:
        all_chunks.extend(chunk_file(repo_file, chunk_size=chunk_size, overlap=overlap))
    return all_chunks
