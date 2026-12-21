import * as crypto from "node:crypto";
import * as fs from "node:fs";
import * as vscode from "vscode";
import { detectGitHubOrigin } from "./gitRemote";
import { normalizeBackendUrl, resolveSafeSourcePath } from "./security";

interface SourceChunk {
  file_path: string;
  start_line: number;
  end_line: number;
  score?: number | null;
  text?: string;
}

type WebviewMessage =
  | { type: "ready" }
  | { type: "refreshRepo" }
  | { type: "indexRepo" }
  | { type: "askQuestion"; question: string }
  | { type: "openSource"; filePath: string; startLine: number; endLine?: number };

export class ChatViewProvider implements vscode.WebviewViewProvider {
  public static readonly viewType = "chatWithGithub.sidebarView";

  private _view?: vscode.WebviewView;
  private _detectedRepoUrl: string | null = null;

  constructor(private readonly _extensionUri: vscode.Uri) {}

  public resolveWebviewView(webviewView: vscode.WebviewView): void {
    this._view = webviewView;

    webviewView.webview.options = {
      enableScripts: true,
      localResourceRoots: [this._extensionUri],
    };

    webviewView.webview.html = this._getHtmlForWebview(webviewView.webview);

    webviewView.webview.onDidReceiveMessage(async (msg: WebviewMessage) => {
      switch (msg.type) {
        case "ready":
        case "refreshRepo":
          await this._refreshDetectedRepo();
          break;
        case "indexRepo":
          await this._handleIndexRepo();
          break;
        case "askQuestion":
          await this._handleAskQuestion(msg.question);
          break;
        case "openSource":
          await this._handleOpenSource(msg.filePath, msg.startLine);
          break;
      }
    });
  }

  private _getWorkspaceRoot(): string | null {
    const folders = vscode.workspace.workspaceFolders;
    if (!folders || folders.length === 0) {
      return null;
    }
    return folders[0].uri.fsPath;
  }

  private _getBackendUrl(): string {
    const raw = vscode.workspace
      .getConfiguration("chatWithGithub")
      .get<string>("backendUrl", "http://127.0.0.1:8000");
    return normalizeBackendUrl(raw);
  }

  private async _refreshDetectedRepo(): Promise<void> {
    const root = this._getWorkspaceRoot();
    if (!root) {
      this._detectedRepoUrl = null;
      this._postMessage({
        type: "repoDetected",
        repoUrl: null,
        message: "Open a workspace folder with a GitHub origin remote.",
      });
      return;
    }

    this._detectedRepoUrl = await detectGitHubOrigin(root);
    this._postMessage({
      type: "repoDetected",
      repoUrl: this._detectedRepoUrl,
      message: this._detectedRepoUrl
        ? null
        : "No GitHub 'origin' remote found in this workspace.",
    });
  }

  private async _handleIndexRepo(): Promise<void> {
    if (!this._detectedRepoUrl) {
      await this._refreshDetectedRepo();
    }
    if (!this._detectedRepoUrl) {
      this._postMessage({
        type: "indexResult",
        ok: false,
        message: "No GitHub origin remote detected in the open workspace.",
      });
      return;
    }

    let backendUrl: string;
    try {
      backendUrl = this._getBackendUrl();
    } catch (err) {
      this._postMessage({
        type: "indexResult",
        ok: false,
        message: err instanceof Error ? err.message : "Invalid backend URL.",
      });
      return;
    }

    this._postMessage({ type: "indexLoading", loading: true });
    try {
      const response = await fetch(`${backendUrl}/index`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repo_url: this._detectedRepoUrl }),
      });

      const data = (await response.json().catch(() => null)) as
        | { files_indexed?: number; chunks_upserted?: number; detail?: string }
        | null;

      if (!response.ok) {
        const detail = data?.detail ?? `HTTP ${response.status} ${response.statusText}`;
        this._postMessage({ type: "indexResult", ok: false, message: detail });
        return;
      }

      const files = data?.files_indexed ?? 0;
      const chunks = data?.chunks_upserted ?? 0;
      this._postMessage({
        type: "indexResult",
        ok: true,
        message: `Indexed ${files} files (${chunks} chunks).`,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this._postMessage({
        type: "indexResult",
        ok: false,
        message: `Could not reach backend at ${backendUrl}: ${msg}`,
      });
    } finally {
      this._postMessage({ type: "indexLoading", loading: false });
    }
  }

  private async _handleAskQuestion(rawQuestion: string): Promise<void> {
    const question = rawQuestion.trim();
    if (!question) {
      this._postMessage({
        type: "askResult",
        ok: false,
        error: "Please enter a question.",
      });
      return;
    }

    if (!this._detectedRepoUrl) {
      await this._refreshDetectedRepo();
    }
    if (!this._detectedRepoUrl) {
      this._postMessage({
        type: "askResult",
        ok: false,
        error: "No GitHub origin remote detected in the open workspace.",
      });
      return;
    }

    let backendUrl: string;
    try {
      backendUrl = this._getBackendUrl();
    } catch (err) {
      this._postMessage({
        type: "askResult",
        ok: false,
        error: err instanceof Error ? err.message : "Invalid backend URL.",
      });
      return;
    }

    this._postMessage({ type: "askLoading", loading: true });
    try {
      const response = await fetch(`${backendUrl}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          repo_url: this._detectedRepoUrl,
          question,
        }),
      });

      const data = (await response.json().catch(() => null)) as
        | { answer?: string; sources?: SourceChunk[]; detail?: string }
        | null;

      if (!response.ok) {
        const detail = data?.detail ?? `HTTP ${response.status} ${response.statusText}`;
        this._postMessage({ type: "askResult", ok: false, error: detail });
        return;
      }

      this._postMessage({
        type: "askResult",
        ok: true,
        answer: data?.answer ?? "",
        sources: Array.isArray(data?.sources) ? data.sources : [],
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this._postMessage({
        type: "askResult",
        ok: false,
        error: `Could not reach backend at ${backendUrl}: ${msg}`,
      });
    } finally {
      this._postMessage({ type: "askLoading", loading: false });
    }
  }

  private async _handleOpenSource(filePath: string, startLine: number): Promise<void> {
    const root = this._getWorkspaceRoot();
    if (!root) {
      vscode.window.showWarningMessage("No workspace folder is open.");
      return;
    }

    const resolved = resolveSafeSourcePath(root, filePath);
    if (!resolved) {
      vscode.window.showWarningMessage(`Unsafe or invalid source path: ${filePath}`);
      return;
    }

    if (!fs.existsSync(resolved)) {
      vscode.window.showWarningMessage(`File not found in workspace: ${filePath}`);
      return;
    }

    const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(resolved));
    const editor = await vscode.window.showTextDocument(doc, { preview: false });

    const zeroBasedLine = Math.max(0, Math.min((startLine || 1) - 1, Math.max(0, doc.lineCount - 1)));
    const pos = new vscode.Position(zeroBasedLine, 0);
    const range = new vscode.Range(pos, pos);
    editor.selection = new vscode.Selection(pos, pos);
    editor.revealRange(range, vscode.TextEditorRevealType.InCenter);
  }

  private _postMessage(payload: Record<string, unknown>): void {
    this._view?.webview.postMessage(payload);
  }

  private _getHtmlForWebview(webview: vscode.Webview): string {
    const nonce = crypto.randomBytes(16).toString("hex");

    return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Chat with GitHub Repo</title>
  <style>
    body {
      font-family: var(--vscode-font-family);
      font-size: var(--vscode-font-size);
      color: var(--vscode-foreground);
      padding: 10px;
      margin: 0;
      display: flex;
      flex-direction: column;
      gap: 10px;
      height: 100vh;
      box-sizing: border-box;
    }
    .repo-bar {
      display: flex;
      flex-direction: column;
      gap: 6px;
      padding: 8px;
      border: 1px solid var(--vscode-panel-border);
      border-radius: 4px;
      background: var(--vscode-editorWidget-background);
    }
    .repo-url {
      font-size: 12px;
      word-break: break-all;
      color: var(--vscode-descriptionForeground);
    }
    .row {
      display: flex;
      gap: 6px;
    }
    button {
      background: var(--vscode-button-background);
      color: var(--vscode-button-foreground);
      border: none;
      padding: 6px 10px;
      border-radius: 3px;
      cursor: pointer;
    }
    button:hover:not(:disabled) {
      background: var(--vscode-button-hoverBackground);
    }
    button:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }
    button.secondary {
      background: var(--vscode-button-secondaryBackground);
      color: var(--vscode-button-secondaryForeground);
    }
    .status {
      font-size: 12px;
      min-height: 16px;
    }
    .status.error {
      color: var(--vscode-errorForeground);
    }
    .status.ok {
      color: var(--vscode-testing-iconPassed);
    }
    .messages {
      flex: 1;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 10px;
      padding-right: 2px;
    }
    .msg {
      padding: 8px;
      border-radius: 4px;
      border: 1px solid var(--vscode-panel-border);
      white-space: pre-wrap;
      word-break: break-word;
    }
    .msg.user {
      background: var(--vscode-textBlockQuote-background);
    }
    .msg.assistant {
      background: var(--vscode-editor-background);
    }
    .msg.error {
      border-color: var(--vscode-errorForeground);
      color: var(--vscode-errorForeground);
    }
    .sources {
      margin-top: 8px;
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
    }
    .source-btn {
      font-size: 11px;
      padding: 2px 6px;
      background: var(--vscode-badge-background);
      color: var(--vscode-badge-foreground);
      border-radius: 3px;
    }
    .composer {
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    textarea {
      width: 100%;
      min-height: 54px;
      resize: vertical;
      box-sizing: border-box;
      padding: 6px;
      font-family: inherit;
      font-size: inherit;
      color: var(--vscode-input-foreground);
      background: var(--vscode-input-background);
      border: 1px solid var(--vscode-input-border);
      border-radius: 3px;
    }
  </style>
</head>
<body>
  <div class="repo-bar">
    <div id="repoUrl" class="repo-url">Detecting GitHub origin...</div>
    <div class="row">
      <button id="indexBtn" disabled>Index repo</button>
      <button id="refreshBtn" class="secondary">Refresh</button>
    </div>
    <div id="indexStatus" class="status"></div>
  </div>

  <div id="messages" class="messages"></div>

  <div class="composer">
    <textarea id="questionInput" placeholder="Ask a question about this repository..."></textarea>
    <div class="row">
      <button id="sendBtn" disabled>Ask</button>
      <span id="askStatus" class="status"></span>
    </div>
  </div>

  <script nonce="${nonce}">
    const vscode = acquireVsCodeApi();
    const repoUrlEl = document.getElementById("repoUrl");
    const indexBtn = document.getElementById("indexBtn");
    const refreshBtn = document.getElementById("refreshBtn");
    const indexStatusEl = document.getElementById("indexStatus");
    const messagesEl = document.getElementById("messages");
    const questionInput = document.getElementById("questionInput");
    const sendBtn = document.getElementById("sendBtn");
    const askStatusEl = document.getElementById("askStatus");

    let hasRepo = false;
    let isIndexing = false;
    let isAsking = false;

    function escapeHtml(value) {
      return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }

    function updateButtons() {
      indexBtn.disabled = !hasRepo || isIndexing;
      sendBtn.disabled = !hasRepo || isAsking;
    }

    function appendMessage(role, text, sources) {
      const card = document.createElement("div");
      card.className = "msg " + role;

      const body = document.createElement("div");
      // Use escaped text via textContent so model output can never execute HTML/scripts
      body.innerHTML = escapeHtml(text);
      card.appendChild(body);

      if (Array.isArray(sources) && sources.length > 0) {
        const sourcesWrap = document.createElement("div");
        sourcesWrap.className = "sources";
        for (const src of sources) {
          const btn = document.createElement("button");
          btn.className = "source-btn";
          btn.type = "button";
          btn.textContent = src.file_path + ":" + src.start_line + "-" + src.end_line;
          btn.addEventListener("click", () => {
            vscode.postMessage({
              type: "openSource",
              filePath: src.file_path,
              startLine: src.start_line,
              endLine: src.end_line
            });
          });
          sourcesWrap.appendChild(btn);
        }
        card.appendChild(sourcesWrap);
      }

      messagesEl.appendChild(card);
      messagesEl.scrollTop = messagesEl.scrollHeight;
    }

    indexBtn.addEventListener("click", () => {
      indexStatusEl.className = "status";
      indexStatusEl.textContent = "";
      vscode.postMessage({ type: "indexRepo" });
    });

    refreshBtn.addEventListener("click", () => {
      vscode.postMessage({ type: "refreshRepo" });
    });

    function submitQuestion() {
      const q = questionInput.value.trim();
      if (!q || !hasRepo || isAsking) return;
      appendMessage("user", q);
      questionInput.value = "";
      vscode.postMessage({ type: "askQuestion", question: q });
    }

    sendBtn.addEventListener("click", submitQuestion);
    questionInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submitQuestion();
      }
    });

    window.addEventListener("message", (event) => {
      const msg = event.data;
      switch (msg.type) {
        case "repoDetected":
          hasRepo = Boolean(msg.repoUrl);
          repoUrlEl.textContent = msg.repoUrl || msg.message || "No GitHub repo detected.";
          updateButtons();
          break;
        case "indexLoading":
          isIndexing = Boolean(msg.loading);
          indexBtn.textContent = isIndexing ? "Indexing..." : "Index repo";
          updateButtons();
          break;
        case "indexResult":
          indexStatusEl.className = "status " + (msg.ok ? "ok" : "error");
          indexStatusEl.textContent = msg.message || "";
          break;
        case "askLoading":
          isAsking = Boolean(msg.loading);
          askStatusEl.className = "status";
          askStatusEl.textContent = isAsking ? "Thinking..." : "";
          updateButtons();
          break;
        case "askResult":
          if (msg.ok) {
            appendMessage("assistant", msg.answer || "", msg.sources || []);
          } else {
            appendMessage("error", msg.error || "Request failed.");
          }
          break;
      }
    });

    vscode.postMessage({ type: "ready" });
  </script>
</body>
</html>`;
  }
}
