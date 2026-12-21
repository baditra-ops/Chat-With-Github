"""Tests for repository file filtering, UTF-8 reading, and size limits."""

from pathlib import Path
import os
import pytest

from app.repo_loader import RepoTooLargeError, load_repo_files


def test_reads_utf8_in_any_language_and_skips_unwanted_files(tmp_path: Path) -> None:
    # Valid UTF-8 files in multiple programming and human languages
    (tmp_path / "main.py").write_text("print('hello 世界')\n", encoding="utf-8")
    (tmp_path / "notes.md").write_text("# Привет мир\nこんにちは\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.rs").write_text("fn main() {}\n", encoding="utf-8")

    # Ignored dependency / build / vcs folders
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "pkg.js").write_text("module.exports = 1;\n", encoding="utf-8")
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "bundle.js").write_text("console.log(1);\n", encoding="utf-8")

    # Lock files
    (tmp_path / "package-lock.json").write_text('{"lockfileVersion": 3}\n', encoding="utf-8")
    (tmp_path / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (tmp_path / "custom.lock").write_text("locked\n", encoding="utf-8")

    # Secret files
    (tmp_path / ".env").write_text("SECRET=123\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("SECRET=456\n", encoding="utf-8")
    (tmp_path / "server.pem").write_text("-----BEGIN PRIVATE KEY-----\n", encoding="utf-8")

    # Binary / non-UTF-8 files
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    (tmp_path / "raw.txt").write_bytes(b"hello\x00world")
    (tmp_path / "latin1.txt").write_bytes(b"\xff\xfe\xfd")

    # File over 500 KB
    (tmp_path / "huge.txt").write_text("a" * (500 * 1024 + 1), encoding="utf-8")

    # Empty file
    (tmp_path / "empty.py").write_text("   \n\t\n", encoding="utf-8")

    files, stats = load_repo_files(tmp_path, max_file_size_bytes=500 * 1024)
    paths = {f.path for f in files}

    assert paths == {"main.py", "notes.md", "src/app.rs"}
    assert stats.files_read == 3
    assert stats.skipped_lock_files == 3
    assert stats.skipped_secrets == 3
    assert stats.skipped_binary_or_non_utf8 == 3
    assert stats.skipped_too_large == 1
    assert stats.skipped_empty == 1


def test_skips_symlinks(tmp_path: Path) -> None:
    target = tmp_path / "real.py"
    target.write_text("x = 1\n", encoding="utf-8")
    link = tmp_path / "link.py"

    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this Windows host.")

    files, stats = load_repo_files(tmp_path)
    assert [f.path for f in files] == ["real.py"]
    assert stats.skipped_symlinks == 1


def test_skips_symlinks_mocked(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "real.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "fake_link.py").write_text("y = 2\n", encoding="utf-8")
    (tmp_path / "linked_dir").mkdir()
    (tmp_path / "linked_dir" / "inside.py").write_text("z = 3\n", encoding="utf-8")

    orig_is_symlink = Path.is_symlink

    def fake_is_symlink(self: Path) -> bool:
        if self.name in {"fake_link.py", "linked_dir"}:
            return True
        return orig_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)

    files, stats = load_repo_files(tmp_path)
    assert [f.path for f in files] == ["real.py"]
    assert stats.skipped_symlinks == 2


def test_enforces_repo_size_limit(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("x" * 600, encoding="utf-8")
    (tmp_path / "b.txt").write_text("y" * 600, encoding="utf-8")

    with pytest.raises(RepoTooLargeError):
        load_repo_files(tmp_path, max_file_size_bytes=500 * 1024, max_repo_size_bytes=1000)
