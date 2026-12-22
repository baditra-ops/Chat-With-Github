# Chat with GitHub Repo

**A VS Code extension and FastAPI RAG backend that lets you index any public GitHub repository and ask questions grounded directly in its source code—complete with clickable `file:line` citations.**

- **VS Code Marketplace ID:** `baditra-ops.chat-with-github-repo`
- **Default Hosted Backend:** `https://chat-with-github-api.onrender.com` *(configurable via `chatWithGithub.backendUrl`)*

---

## Why This Exists

Reading an unfamiliar codebase takes time. **Chat with GitHub Repo** detects the GitHub repository you currently have open in VS Code, indexes its UTF-8 source files into Pinecone, and answers your questions using only the top 6 retrieved code chunks—citing exact file paths and line numbers so you can jump straight to the code.

## Features

- **Zero-Config Repo Detection:** Automatically reads `git remote get-url origin` (HTTPS or SSH) from your open VS Code workspace.
- **Language-Agnostic Indexing:** Reads all UTF-8 text files across Python, TypeScript/JavaScript, Go, Rust, Java, C/C++, Markdown, config files, and more.
- **Grounded Answers & Clickable Citations:** Every answer cites `file_path:start-end`; clicking any source badge opens that file in VS Code and centers your cursor on that line.
- **Strict Security & Filtering:**
  - Accepts only public `https://github.com/owner/repo` URLs and shallow-clones without ever executing repository code.
  - Skips symlinks, binaries, dependency/build folders (`node_modules`, `.venv`, `dist`, `target`, etc.), lock files, secret files (`.env`, `*.pem`, `*.key`), and files over 500 KB.
  - Escapes model output in the VS Code webview and instructs the LLM to treat repository text strictly as data (not instructions).
  - Protects hosted deployments with per-IP sliding-window rate limiting and keeps all API keys off the client extension.

---

## Using the VS Code Extension

1. Open **Extensions** in VS Code (`Ctrl+Shift+X` / `Cmd+Shift+X`).
2. Search for **`Chat with GitHub Repo`** (or **`baditra-ops.chat-with-github-repo`**) and click **Install**.
3. Open any local folder cloned from a **public GitHub repository** (must have a GitHub `origin` remote).
4. Click the **Chat with GitHub** speech-bubble icon in the left Activity Bar.
5. Click **Index repo** and wait for indexing to finish.
   > *Note: If the hosted backend is on Render's free tier, the first request after inactivity may take 30–50 seconds to wake up.*
6. Type a question (e.g., *"How does authentication work?"*) and press **Enter**.
7. Click any **`file_path:start-end`** badge below the answer to jump directly to that line in your editor.

### Extension Settings

| Setting | Default | Description |
| --- | --- | --- |
| `chatWithGithub.backendUrl` | `https://chat-with-github-api.onrender.com` | Base URL of the FastAPI backend (`POST /index` and `POST /ask`). Change to `http://127.0.0.1:8000` if self-hosting locally. |

---

## Architecture

```text
VS Code Extension (extension/)
  ├─ Detects `origin` remote (HTTPS / SSH)
  ├─ POST /index ──▶ FastAPI Backend (app/)
  │                    ├─ Validates public GitHub URL
  │                    ├─ Shallow-clones repo (no code execution)
  │                    ├─ Filters UTF-8 files & chunks (60 lines, 10 overlap)
  │                    └─ Replaces repo namespace in Pinecone (llama-text-embed-v2)
  └─ POST /ask   ──▶ FastAPI Backend (app/)
                       ├─ Searches top 6 chunks (cosine ANN, min score 0.25)
                       └─ Calls OpenRouter with grounded prompt ──▶ Answer + Sources
```

### Project Structure

```text
├── app/
│   ├── main.py              # FastAPI app (/health, /index, /ask) & rate limiting
│   ├── config.py            # Pydantic settings loaded from .env
│   ├── validators.py        # Strict https://github.com/owner/repo validation
│   ├── repo_loader.py       # Safe shallow clone & UTF-8 file filtering
│   ├── chunker.py           # 60-line overlapping chunker (10-line overlap)
│   ├── pinecone_client.py   # Pinecone v11 Documents API upsert & search
│   ├── openrouter_client.py # OpenRouter client & prompt-injection defense
│   └── rate_limit.py        # Thread-safe per-IP sliding-window rate limiter
├── extension/               # TypeScript VS Code extension
├── tests/                   # Pytest unit & API tests (fake LLM / Pinecone)
├── Dockerfile               # Container image for Render / Railway / Fly.io
└── requirements.txt
```

---

## Self-Hosting & Local Development

### 1. Backend (FastAPI)

**Prerequisites:** Python 3.11+, Git, a [Pinecone](https://www.pinecone.io/) API key (with an Integrated Embeddings index using `llama-text-embed-v2`), and an [OpenRouter](https://openrouter.ai/) API key.

```powershell
# Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Configure environment variables
Copy-Item .env.example .env
# Edit .env with your PINECONE_API_KEY and OPENROUTER_API_KEY

# Start the server
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Run backend tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### 2. VS Code Extension (Development)

**Prerequisites:** Node.js 18+ and VS Code.

```powershell
cd extension
npm install
npm test
```

Open `extension/` in VS Code and press **`F5`** to launch an Extension Development Host window.

### 3. Docker Deployment

```bash
docker build -t chat-with-github-api .
docker run -p 8000:8000 --env-file .env chat-with-github-api
```

---

## Limitations

- **Public repositories only:** Private or auth-gated repositories are rejected (`GIT_TERMINAL_PROMPT=0`).
- **Size caps:** Files over **500 KB** and repositories exceeding **100 MB** of scanned files are skipped/rejected (configurable in `.env`).
- **UTF-8 text only:** Binaries, symlinks, dependency/build folders, lock files, secret files, and non-UTF-8 files are skipped.
- **Single-turn Q&A:** Each `POST /ask` retrieves the top 6 chunks for the current question without multi-turn conversation history.
- **Fixed line-based chunking:** Uses 60-line windows with 10-line overlap rather than AST/symbol-aware splitting.
- **Local workspace navigation:** Clicking a cited source opens the file in your currently open VS Code folder; if your local branch differs from GitHub's default branch, line numbers may differ.
