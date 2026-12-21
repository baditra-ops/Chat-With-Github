"""Strict validation for public GitHub repository URLs."""

import re
from dataclasses import dataclass
from urllib.parse import urlparse

# GitHub username/org rules: 1-39 chars, alphanumeric or single hyphens, cannot start/end with hyphen
_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
# GitHub repo name rules: 1-100 chars of [A-Za-z0-9._-], not "." or ".."
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


@dataclass(frozen=True)
class ParsedGitHubRepo:
    """Normalized representation of a public GitHub repository URL."""

    owner: str
    repo: str
    clone_url: str
    namespace: str


class InvalidGitHubURLError(ValueError):
    """Raised when the provided URL is not a valid https://github.com/owner/repo URL."""


def parse_github_repo_url(raw_url: str) -> ParsedGitHubRepo:
    """Validate and normalize a public GitHub repository URL.

    Accepts only `https://github.com/<owner>/<repo>` (with optional trailing `/`
    or `.git`). Rejects any other scheme, host, port, credentials, subpath,
    query string, or fragment.
    """
    if not isinstance(raw_url, str):
        raise InvalidGitHubURLError("Repository URL must be a string.")

    url = raw_url.strip()
    if not url:
        raise InvalidGitHubURLError("Repository URL cannot be empty.")

    parsed = urlparse(url)

    if parsed.scheme != "https":
        raise InvalidGitHubURLError("Only https://github.com/owner/repo URLs are allowed.")

    # netloc must be strictly 'github.com' (no userinfo, no port, no subdomains)
    if parsed.netloc.lower() != "github.com":
        raise InvalidGitHubURLError("Only github.com URLs are allowed.")

    if parsed.params or parsed.query or parsed.fragment:
        raise InvalidGitHubURLError("URL must not contain query parameters, fragments, or matrix params.")

    path = parsed.path.rstrip("/")
    parts = [p for p in path.split("/") if p]
    if len(parts) != 2:
        raise InvalidGitHubURLError("URL path must be strictly /owner/repo.")

    owner, repo = parts
    if repo.endswith(".git"):
        repo = repo[:-4]

    if not _OWNER_RE.match(owner):
        raise InvalidGitHubURLError(f"Invalid GitHub owner name: {owner!r}")

    if repo in {".", ".."} or not _REPO_RE.match(repo):
        raise InvalidGitHubURLError(f"Invalid GitHub repository name: {repo!r}")

    normalized_owner = owner.lower()
    normalized_repo = repo.lower()

    return ParsedGitHubRepo(
        owner=owner,
        repo=repo,
        clone_url=f"https://github.com/{owner}/{repo}.git",
        namespace=f"{normalized_owner}/{normalized_repo}",
    )
