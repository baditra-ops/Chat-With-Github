# Chat with GitHub Repo

Index any public GitHub repository and ask grounded questions directly from the VS Code sidebar.

## Features
- **Automatic GitHub remote detection**: Reads `git remote get-url origin` (HTTPS or SSH) from the open workspace.
- **One-click indexing**: Click **Index repo** to index all UTF-8 source files into Pinecone.
- **Grounded Q&A with clickable citations**: Answers cite `file_path:start-end`, and clicking any source badge opens that file at the exact line.
- **No API keys in the extension**: All Pinecone and OpenRouter keys stay on the backend.

## Configuration
- `chatWithGithub.backendUrl` (default: `http://127.0.0.1:8000`): Base URL of your FastAPI backend.

## Source & Self-Hosting
See the repository at [baditra-ops/Chat-With-Github](https://github.com/baditra-ops/Chat-With-Github) for backend setup instructions.
