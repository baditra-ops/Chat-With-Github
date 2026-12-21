"""Tests for GitHub URL validation."""

import pytest

from app.validators import InvalidGitHubURLError, parse_github_repo_url


@pytest.mark.parametrize(
    ("url", "expected_namespace", "expected_clone_url"),
    [
        ("https://github.com/tiangolo/fastapi", "tiangolo/fastapi", "https://github.com/tiangolo/fastapi.git"),
        ("https://github.com/tiangolo/fastapi/", "tiangolo/fastapi", "https://github.com/tiangolo/fastapi.git"),
        ("https://github.com/tiangolo/fastapi.git", "tiangolo/fastapi", "https://github.com/tiangolo/fastapi.git"),
        ("  https://github.com/MyOrg/My_Repo.js  ", "myorg/my_repo.js", "https://github.com/MyOrg/My_Repo.js.git"),
    ],
)
def test_valid_github_urls(url: str, expected_namespace: str, expected_clone_url: str) -> None:
    parsed = parse_github_repo_url(url)
    assert parsed.namespace == expected_namespace
    assert parsed.clone_url == expected_clone_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "http://github.com/owner/repo",
        "git@github.com:owner/repo.git",
        "ssh://git@github.com/owner/repo.git",
        "https://www.github.com/owner/repo",
        "https://gitlab.com/owner/repo",
        "https://user:pass@github.com/owner/repo",
        "https://github.com:443/owner/repo",
        "https://github.com/owner",
        "https://github.com/owner/repo/tree/main",
        "https://github.com/owner/repo?tab=readme",
        "https://github.com/owner/repo#readme",
        "https://github.com/-bad/repo",
        "https://github.com/owner/..",
        "C:\\local\\path",
        "/tmp/local/repo",
    ],
)
def test_invalid_github_urls_rejected(bad_url: str) -> None:
    with pytest.raises(InvalidGitHubURLError):
        parse_github_repo_url(bad_url)
