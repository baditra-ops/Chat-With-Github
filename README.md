# Chat with GitHub Repo

A FastAPI backend and TypeScript VS Code extension that indexes public GitHub repositories into Pinecone (with integrated embeddings) and answers questions grounded strictly in retrieved code chunks via OpenRouter.

## Architecture

- **Backend (`app/`)**:
  - `POST /index`: Validates a public `https://github.com/owner/repo` URL, shallow-clones it to a temporary directory without executing repo code, filters files, chunks into 60-line windows with 10-line overlap, and replaces the repo's Pinecone namespace.
  - `POST /ask`: Retrieves the top 6 chunks from that repo's Pinecone namespace and calls OpenRouter with a grounded prompt that requires `file_path:start-end` citations and treats repository text strictly as untrusted data.
  - `GET /health`: Liveness check.
- **VS Code Extension (`extension/`)**:
  - Sidebar chat view (`Chat with GitHub` in the Activity Bar).
  - Detects the open workspace's GitHub `origin` remote (HTTPS or SSH).
  - Provides an **Index repo** button and a chat box with loading/error states.
  - Clicking any returned source (`file_path:start-end`) opens that local file at that line.
  - Keeps all API keys out of the extension and escapes model output in the webview.

---

## Setup Steps

### 1. Backend Setup

**Prerequisites:** Python 3.11+, Git, a Pinecone API key, and an OpenRouter API key.

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. Configure environment variables
Copy-Item .env.example .env
# Edit .env and set PINECONE_API_KEY and OPENROUTER_API_KEY
```

Run the backend locally:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Run backend unit & API tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### 2. VS Code Extension Setup

**Prerequisites:** Node.js 18+ and VS Code.

```powershell
cd extension
npm install
npm test
```

To run the extension in VS Code:
1. Open the `extension/` folder in VS Code.
2. Press `F5` to launch an **Extension Development Host** window.
3. In the new window, open any folder that has a GitHub `origin` remote.
4. Click the **Chat with GitHub** icon in the Activity Bar, click **Index repo**, and ask questions.
5. Configure `chatWithGithub.backendUrl` in VS Code Settings if your backend is not running on `http://127.0.0.1:8000`.

---

## Limitations

- **Public repositories only**: `git clone` runs with `GIT_TERMINAL_PROMPT=0`; private or auth-gated repositories are rejected.
- **File & repository size caps**: Individual files over **500 KB** and repositories exceeding **100 MB** of scanned files are skipped/rejected (configurable via `.env`).
- **UTF-8 text only**: Binary files, symlinks, dependency/build folders (`node_modules`, `.venv`, `dist`, `target`, etc.), lock files (`*.lock`, `package-lock.json`, `go.sum`, etc.), secret files (`.env`, `.env.*`, `*.pem`, `*.key`), and non-UTF-8 files are skipped.
- **Fixed line-based chunking**: Uses 60-line chunks with 10-line overlap rather than AST/symbol-aware splitting, so very large functions or cross-file call chains may span multiple chunks.
- **Single-turn Q&A**: `POST /ask` retrieves the top 6 chunks for the current question without multi-turn conversation history.
- **Local source navigation**: Clicking a cited source opens the file in the currently open VS Code workspace; if the local branch differs from GitHub's default branch, line numbers may differ.
- **Pinecone SDK v11 Document-schema indexes**: `pinecone>=11` creates integrated-embedding indexes with a Document schema (`index.documents.*`), whereas `app/pinecone_client.py` currently targets the legacy Records API (`index.delete` / `index.upsert_records` / `index.search`).
