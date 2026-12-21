"""Safe shallow cloning and UTF-8 text file filtering for GitHub repositories."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

# Dependency, build, VCS, and cache directories to skip completely
IGNORED_DIRS: frozenset[str] = frozenset({
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "env",
    ".env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    "dist",
    "build",
    "out",
    "target",
    "bin",
    "obj",
    ".next",
    ".nuxt",
    ".svelte-kit",
    ".turbo",
    ".vercel",
    ".netlify",
    "coverage",
    "htmlcov",
    ".gradle",
    ".idea",
    ".vscode",
    "vendor",
    "pods",
    ".cargo",
})

# Exact lock-file names to skip
LOCK_FILES: frozenset[str] = frozenset({
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "bun.lockb",
    "bun.lock",
    "poetry.lock",
    "pipfile.lock",
    "uv.lock",
    "cargo.lock",
    "gemfile.lock",
    "composer.lock",
    "go.sum",
    "flake.lock",
    "pubspec.lock",
    "podfile.lock",
    "paket.lock",
    "mix.lock",
    "gradle.lockfile",
})

# Secret filenames and extensions to skip
SECRET_FILENAMES: frozenset[str] = frozenset({
    ".env",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".htpasswd",
    "id_rsa",
    "id_ed25519",
    "id_dsa",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "credentials.json",
})

SECRET_EXTENSIONS: frozenset[str] = frozenset({
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
    ".kdbx",
})

# Fast-path binary extensions (we still check null bytes and UTF-8 decoding for everything else)
BINARY_EXTENSIONS: frozenset[str] = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tiff", ".avif",
    ".pdf", ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar",
    ".exe", ".dll", ".so", ".dylib", ".a", ".lib", ".o", ".obj",
    ".pyc", ".pyo", ".pyd", ".class", ".jar", ".war", ".ear", ".wasm",
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp3", ".mp4", ".wav", ".ogg", ".flac", ".avi", ".mov", ".mkv", ".webm",
    ".sqlite", ".sqlite3", ".db", ".mdb",
    ".bin", ".dat", ".iso", ".img", ".dmg",
})


@dataclass(frozen=True)
class RepoFile:
    """A single readable UTF-8 text file from a repository."""

    path: str
    content: str


@dataclass
class LoadStats:
    """Counts of processed and skipped files for observability."""

    files_read: int = 0
    total_bytes_scanned: int = 0
    skipped_symlinks: int = 0
    skipped_too_large: int = 0
    skipped_secrets: int = 0
    skipped_lock_files: int = 0
    skipped_binary_or_non_utf8: int = 0
    skipped_empty: int = 0


class RepoCloneError(RuntimeError):
    """Raised when git clone fails or times out."""


class RepoTooLargeError(ValueError):
    """Raised when the repository exceeds the configured size limit."""


def _handle_remove_readonly(func, path, _exc_info) -> None:
    """Clear read-only attributes on Windows (needed for .git pack files) before deleting."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


@contextmanager
def safe_temp_dir(prefix: str = "gh_repo_") -> Iterator[Path]:
    """Create a temporary directory that cleans up read-only git files reliably on Windows."""
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        yield tmp
    finally:
        shutil.rmtree(tmp, onerror=_handle_remove_readonly)


def shallow_clone_repo(clone_url: str, target_dir: Path, timeout_seconds: int = 120) -> None:
    """Shallow-clone a public repository without executing any repository code."""
    env = os.environ.copy()
    # Prevent git from hanging on username/password prompts for private repos
    env["GIT_TERMINAL_PROMPT"] = "0"

    cmd = [
        "git",
        "clone",
        "--depth",
        "1",
        "--single-branch",
        "--no-tags",
        "-c",
        "core.symlinks=false",
        "-c",
        "core.fsmonitor=false",
        clone_url,
        str(target_dir),
    ]

    try:
        result = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RepoCloneError(f"Cloning timed out after {timeout_seconds}s.") from exc
    except OSError as exc:
        raise RepoCloneError(f"Failed to execute git: {exc}") from exc

    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        raise RepoCloneError(
            f"Could not clone repository (it may not exist or may be private). {stderr}"
        )


def _is_secret_file(filename_lower: str) -> bool:
    if filename_lower in SECRET_FILENAMES or filename_lower.startswith(".env."):
        return True
    if any(filename_lower.endswith(ext) for ext in SECRET_EXTENSIONS):
        return True
    if filename_lower.startswith(("id_rsa.", "id_ed25519.", "id_dsa.")):
        return True
    return False


def _is_lock_file(filename_lower: str) -> bool:
    return filename_lower in LOCK_FILES or filename_lower.endswith(".lock")


def load_repo_files(
    repo_dir: Path,
    max_file_size_bytes: int = 500 * 1024,
    max_repo_size_bytes: int = 100 * 1024 * 1024,
) -> tuple[list[RepoFile], LoadStats]:
    """Walk a cloned repository and read all eligible UTF-8 text files."""
    files: list[RepoFile] = []
    stats = LoadStats()

    for root, dirs, filenames in os.walk(repo_dir, topdown=True, followlinks=False):
        root_path = Path(root)

        # Prune ignored directories and symlinked directories in-place
        kept_dirs: list[str] = []
        for dirname in dirs:
            dir_path = root_path / dirname
            if dir_path.is_symlink():
                stats.skipped_symlinks += 1
                continue
            if dirname.lower() in IGNORED_DIRS:
                continue
            kept_dirs.append(dirname)
        dirs[:] = kept_dirs

        for filename in sorted(filenames):
            file_path = root_path / filename

            if file_path.is_symlink():
                stats.skipped_symlinks += 1
                continue

            try:
                file_size = file_path.stat().st_size
            except OSError:
                continue

            stats.total_bytes_scanned += file_size
            if stats.total_bytes_scanned > max_repo_size_bytes:
                raise RepoTooLargeError(
                    f"Repository exceeds the {max_repo_size_bytes // (1024 * 1024)} MB size limit."
                )

            filename_lower = filename.lower()

            if _is_secret_file(filename_lower):
                stats.skipped_secrets += 1
                continue

            if _is_lock_file(filename_lower):
                stats.skipped_lock_files += 1
                continue

            if file_size == 0:
                stats.skipped_empty += 1
                continue

            if file_size > max_file_size_bytes:
                stats.skipped_too_large += 1
                continue

            if file_path.suffix.lower() in BINARY_EXTENSIONS:
                stats.skipped_binary_or_non_utf8 += 1
                continue

            try:
                raw = file_path.read_bytes()
            except OSError:
                continue

            if b"\x00" in raw:
                stats.skipped_binary_or_non_utf8 += 1
                continue

            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                stats.skipped_binary_or_non_utf8 += 1
                continue

            # Strip optional UTF-8 BOM
            if text.startswith("\ufeff"):
                text = text[1:]

            if not text.strip():
                stats.skipped_empty += 1
                continue

            rel_path = file_path.relative_to(repo_dir).as_posix()
            files.append(RepoFile(path=rel_path, content=text))
            stats.files_read += 1

    return files, stats
