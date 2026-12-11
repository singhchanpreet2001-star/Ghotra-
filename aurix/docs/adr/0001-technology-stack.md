# ADR 0001 – Technology stack

**Status:** accepted (2026-12-11)

## Decision

| Concern | Choice | Why |
|---|---|---|
| Core backend | Python 3.11+, FastAPI, async SQLAlchemy 2 | Best ecosystem for AI, speech (faster-whisper, openWakeWord, Silero VAD), science (NumPy/SciPy) and data; async fits long model/tool calls |
| Database | PostgreSQL 16 + pgvector; SQLite for dev/tests | One store for relational data, JSON transcripts and vectors; fewer moving parts than a separate vector DB |
| Console | React 19 + TypeScript + Vite, served by Core | Mainstream, fast to build; same build works as a PWA (M5) |
| Desktop shell | **Deferred.** Browser/PWA first; Tauri (not Electron) if a native shell becomes necessary | A browser tab or installed PWA gives the same UI without bundling Chromium; Tauri is ~10× smaller than Electron if hotkeys/tray are needed |
| AI | Anthropic Claude API via official SDK; provider interface for others | Strong tool use and multilingual quality; one vendor keeps cost and security review simple |
| Speech | openWakeWord, Silero VAD, faster-whisper, Piper | Open source, run locally on CPU, privacy-preserving |
| Deployment | Docker Compose, restart policies, health checks | Same stack on Windows (Docker Desktop/WSL2) and a Linux server |
| Remote access | Tailscale/WireGuard VPN | No open ports on the home router |
| Automation | Built-in Postgres-backed scheduler (ADR 0004) | |
| Integrations | MCP client (M4) + direct adapters | MCP gives access to many tools (incl. Home Assistant) with one protocol |

## Not chosen (for now)
- **Electron** – heavy; not needed while a PWA suffices.
- **Separate vector DB (Qdrant/Chroma)** – pgvector is enough at personal scale.
- **LangChain/LlamaIndex** – the orchestration we need is small and must enforce our permission model exactly; frameworks would hide it.
- **OpenAI API** – no capability gap justifies a second paid vendor yet; can be added behind `LLMProvider`.
- **Local LLM as primary** – depends on unknown hardware; API is cheaper than a capable GPU within budget.
