import * as path from "node:path";

/**
 * Escape HTML special characters so untrusted text (e.g. LLM output) cannot execute markup or scripts.
 */
export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/**
 * Resolve a repository-relative file path safely inside `workspaceRoot`.
 * Returns null if the path is absolute or escapes `workspaceRoot`.
 */
export function resolveSafeSourcePath(workspaceRoot: string, relativeFilePath: string): string | null {
  if (!relativeFilePath || path.isAbsolute(relativeFilePath)) {
    return null;
  }

  const rootResolved = path.resolve(workspaceRoot);
  const targetResolved = path.resolve(rootResolved, relativeFilePath);
  const rel = path.relative(rootResolved, targetResolved);

  if (!rel || rel.startsWith("..") || path.isAbsolute(rel)) {
    return null;
  }

  return targetResolved;
}

/**
 * Validate and normalize the configured backend URL.
 */
export function normalizeBackendUrl(rawUrl: string): string {
  const trimmed = rawUrl.trim().replace(/\/+$/, "");
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new Error("Backend URL must be a valid http:// or https:// URL.");
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("Backend URL must use http:// or https://.");
  }

  return trimmed;
}
