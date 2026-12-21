import { execFile } from "node:child_process";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

const OWNER_RE = /^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$/;
const REPO_RE = /^[A-Za-z0-9._-]{1,100}$/;

/**
 * Convert a GitHub HTTPS or SSH remote URL into a canonical
 * `https://github.com/<owner>/<repo>` URL, or return null if invalid/non-GitHub.
 */
export function normalizeGitHubRemote(rawUrl: string): string | null {
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    return null;
  }

  let owner: string | undefined;
  let repo: string | undefined;

  // SCP-like SSH: git@github.com:owner/repo.git
  const scpMatch = /^git@github\.com:([^/]+)\/([^/]+?)(?:\.git)?\/?$/i.exec(trimmed);
  if (scpMatch) {
    [, owner, repo] = scpMatch;
  } else {
    try {
      const parsed = new URL(trimmed);
      const isHttps = parsed.protocol === "https:" && parsed.hostname.toLowerCase() === "github.com" && !parsed.port;
      const isSsh =
        parsed.protocol === "ssh:" &&
        parsed.username === "git" &&
        parsed.hostname.toLowerCase() === "github.com" &&
        !parsed.port;

      if (!isHttps && !isSsh) {
        return null;
      }
      if (parsed.search || parsed.hash) {
        return null;
      }

      const parts = parsed.pathname.replace(/\/+$/, "").split("/").filter(Boolean);
      if (parts.length !== 2) {
        return null;
      }
      owner = parts[0];
      repo = parts[1].endsWith(".git") ? parts[1].slice(0, -4) : parts[1];
    } catch {
      return null;
    }
  }

  if (!owner || !repo) {
    return null;
  }
  if (!OWNER_RE.test(owner) || repo === "." || repo === ".." || !REPO_RE.test(repo)) {
    return null;
  }

  return `https://github.com/${owner}/${repo}`;
}

/**
 * Detect the normalized GitHub `origin` URL for the given workspace folder.
 */
export async function detectGitHubOrigin(workspaceRoot: string): Promise<string | null> {
  try {
    const { stdout } = await execFileAsync("git", ["remote", "get-url", "origin"], {
      cwd: workspaceRoot,
      timeout: 5000,
    });
    return normalizeGitHubRemote(stdout);
  } catch {
    return null;
  }
}
