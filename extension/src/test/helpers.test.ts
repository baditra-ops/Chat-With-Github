import { describe, it } from "node:test";
import * as assert from "node:assert/strict";
import * as path from "node:path";
import { normalizeGitHubRemote } from "../gitRemote";
import { escapeHtml, normalizeBackendUrl, resolveSafeSourcePath } from "../security";

describe("normalizeGitHubRemote", () => {
  it("normalizes HTTPS and SSH GitHub remotes", () => {
    assert.equal(
      normalizeGitHubRemote("https://github.com/octocat/Hello-World"),
      "https://github.com/octocat/Hello-World"
    );
    assert.equal(
      normalizeGitHubRemote("https://github.com/octocat/Hello-World.git"),
      "https://github.com/octocat/Hello-World"
    );
    assert.equal(
      normalizeGitHubRemote("git@github.com:octocat/Hello-World.git"),
      "https://github.com/octocat/Hello-World"
    );
    assert.equal(
      normalizeGitHubRemote("ssh://git@github.com/octocat/Hello-World.git"),
      "https://github.com/octocat/Hello-World"
    );
  });

  it("rejects non-GitHub or malformed remotes", () => {
    assert.equal(normalizeGitHubRemote("https://gitlab.com/a/b.git"), null);
    assert.equal(normalizeGitHubRemote("http://github.com/a/b"), null);
    assert.equal(normalizeGitHubRemote("git@gitlab.com:a/b.git"), null);
    assert.equal(normalizeGitHubRemote("https://github.com/a/b/tree/main"), null);
  });
});

describe("escapeHtml", () => {
  it("escapes HTML tags and quotes from untrusted model output", () => {
    const raw = `<script>alert("xss")</script> & 'test'`;
    assert.equal(
      escapeHtml(raw),
      "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt; &amp; &#39;test&#39;"
    );
  });
});

describe("resolveSafeSourcePath", () => {
  it("resolves valid relative paths inside workspace", () => {
    const root = path.resolve("workspace");
    assert.equal(
      resolveSafeSourcePath(root, "app/main.py"),
      path.resolve(root, "app/main.py")
    );
  });

  it("blocks path traversal and absolute paths", () => {
    const root = path.resolve("workspace");
    assert.equal(resolveSafeSourcePath(root, "../secret.txt"), null);
    assert.equal(resolveSafeSourcePath(root, path.resolve("/etc/passwd")), null);
  });
});

describe("normalizeBackendUrl", () => {
  it("accepts http/https and trims trailing slashes", () => {
    assert.equal(normalizeBackendUrl("http://127.0.0.1:8000/"), "http://127.0.0.1:8000");
    assert.equal(normalizeBackendUrl("https://api.example.com///"), "https://api.example.com");
  });

  it("rejects non-http schemes", () => {
    assert.throws(() => normalizeBackendUrl("ftp://example.com"));
    assert.throws(() => normalizeBackendUrl("not-a-url"));
  });
});
