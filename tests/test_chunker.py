"""Tests for line-based overlapping chunking."""

from app.chunker import chunk_file
from app.repo_loader import RepoFile


def test_chunk_file_60_lines_with_10_overlap() -> None:
    lines = [f"line {i}" for i in range(1, 121)]
    repo_file = RepoFile(path="src/example.py", content="\n".join(lines))

    chunks = chunk_file(repo_file, chunk_size=60, overlap=10)

    # 1..60, 51..110, 101..120
    assert len(chunks) == 3
    assert (chunks[0].start_line, chunks[0].end_line) == (1, 60)
    assert (chunks[1].start_line, chunks[1].end_line) == (51, 110)
    assert (chunks[2].start_line, chunks[2].end_line) == (101, 120)
    assert all(c.file_path == "src/example.py" for c in chunks)
    # Verify 10-line overlap between chunk 0 and chunk 1
    assert chunks[0].text.splitlines()[-10:] == chunks[1].text.splitlines()[:10]


def test_chunk_file_shorter_than_chunk_size() -> None:
    repo_file = RepoFile(path="README.md", content="line 1\nline 2\nline 3")
    chunks = chunk_file(repo_file, chunk_size=60, overlap=10)

    assert len(chunks) == 1
    assert chunks[0].start_line == 1
    assert chunks[0].end_line == 3
    assert chunks[0].text == "line 1\nline 2\nline 3"
