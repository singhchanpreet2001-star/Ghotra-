"""Central configuration. All settings come from environment variables (prefix AURIX_) or a .env file.

Secrets are typed as SecretStr so they never appear in logs, reprs or API responses.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # utf-8-sig: Windows Notepad may save .env with a byte-order mark, which would hide the first setting.
    model_config = SettingsConfigDict(
        env_prefix="AURIX_", env_file=".env", env_file_encoding="utf-8-sig", extra="ignore"
    )

    env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8400
    timezone: str = "Europe/Brussels"

    # Database: PostgreSQL in production, SQLite allowed for development and tests.
    database_url: str = "sqlite+aiosqlite:///./data/aurix.db"

    # Owner authentication. Store only the SHA-256 hex digest of the owner token.
    # Generate with: python -m aurix.security.auth new-token
    owner_token_sha256: str = ""

    # Anthropic. The SDK also reads ANTHROPIC_API_KEY directly; this field lets .env provide it.
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")

    # Model tiers. See docs/adr/0003-model-routing.md.
    model_fast: str = "claude-haiku-5-5"
    model_standard: str = "claude-sonnet-5-5"
    model_deep: str = "claude-opus-5-5"
    default_tier: str = "standard"
    refusal_fallbacks: bool = True

    # Cost control (EUR). Requests are refused once the month's estimated spend reaches the cap.
    monthly_budget_eur: float = 60.0
    usd_to_eur: float = 0.92

    # Agent loop safety.
    max_tool_iterations: int = 12
    max_output_tokens: int = 16000

    # World/research (M2). Web search is billed by Anthropic per search (USD 10 per 1,000) on top of tokens.
    web_tools_enabled: bool = True
    web_max_searches_per_call: int = 5
    web_max_fetches_per_call: int = 5
    web_fetch_max_tokens: int = 20000
    web_search_country: str = "BE"
    # Scholarly search (OpenAlex + arXiv). An e-mail in the OpenAlex "mailto" parameter is optional; empty = none.
    science_search_enabled: bool = True
    openalex_mailto: str = ""
    max_upload_mb: int = 25

    # Semantic memory (M2 part 2). Local embedding model; downloaded once (~0.5 GB) into embedding_cache_dir.
    # Needs: pip install -e ".[semantic]". Without it, memory search uses keywords only.
    semantic_memory: bool = True
    embedding_model: str = "minishlab/potion-multilingual-128M"
    embedding_cache_dir: Path = Path("./data/models")
    memory_min_similarity: float = 0.25

    # Backups (M2 part 2). Automatic copy of the database and workspace; keep the newest `backup_keep`.
    # Point backup_dir at another disk or a synced folder to survive a broken laptop.
    backup_enabled: bool = True
    backup_dir: Path = Path("./data/backups")
    backup_interval_hours: float = 24.0
    backup_keep: int = 7
    # Off-site copies (M5): an encrypted copy of every backup in a synced folder (OneDrive, Google Drive) or on
    # a USB disk, checked by a test restore. Needs AURIX_BACKUP_KEY (python -m aurix.security.vault new-key).
    offsite_dir: Path | None = None
    offsite_keep: int = 14
    backup_key: SecretStr | None = None
    # Ghotra TMS (read-only totals, 0.15.0): the TMS address and the key that is also set as AURIX_READ_KEY there
    tms_url: str = ""
    tms_key: SecretStr | None = None
    # Mail (0.15.0): IMAP with an app password. AURIX reads and writes drafts; it has no way to send.
    mail_user: str = ""
    mail_password: SecretStr | None = None
    mail_imap_host: str = "imap.gmail.com"
    mail_imap_port: int = 993
    # a second mailbox (0.16.0), e.g. the other Gmail address
    mail_user_2: str = ""
    mail_password_2: SecretStr | None = None
    mail_imap_host_2: str = "imap.gmail.com"
    # Outlook / Microsoft 365 via Microsoft Graph (0.16.0): the app's Application (client) ID, not a secret
    outlook_client_id: str = ""
    outlook_token_file: Path = Path("./data/outlook_token.json")
    # Web Push (M5): notifications on the phone. The VAPID key is made on first start and kept here.
    push_enabled: bool = True
    push_key_file: Path = Path("./data/vapid_private.pem")
    # Contact sent to the push services in the signed header; no personal data needed.
    push_contact: str = "mailto:aurix@example.com"
    # Passkeys as second factor for Level-3 approvals, when a passkey exists for the address in use.
    l3_requires_passkey: bool = True

    # Voice (M3). Needs: pip install -e ".[voice]". All speech processing runs locally; audio is never stored.
    voice_enabled: bool = True
    voice_listen: bool = False  # start hands-free listening ("AURIX ...") when the server starts
    # faster-whisper model: base | small | medium | large-v3-turbo. large-v3-turbo (~1.6 GB, downloaded on first
    # start) understands Dutch and Flemish far better than small, at ~1-3 s per sentence on a recent laptop CPU.
    stt_model: str = "large-v3-turbo"
    stt_beam: int = 1  # 1 = greedy: about twice as fast; the large model barely gains from a wider beam
    # Whisper alone recognises Punjabi poorly; Punjabi speech is re-transcribed with this Punjabi model
    # (downloaded on first Punjabi use, ~1.5 GB, MIT licence). Empty = use stt_model for Punjabi too.
    stt_model_pa: str = "aipanjab/faster-whisper-medium-pa"
    tts_voice_nl: str = "nl_BE-nathalie-medium"
    tts_voice_en: str = "en_GB-alba-medium"
    tts_voice_pa: str = ""  # no local Punjabi voice yet (see docs/OPEN_QUESTIONS.md)
    voice_cache_dir: Path = Path("./data/models")
    voice_follow_up_seconds: float = 8.0
    voice_input_device: str | None = None
    # The language you mostly speak: when the recogniser hesitates (e.g. "AURIX" sounds English) it picks this one.
    voice_language: str = "nl"
    # Names and words you often say (people, places, your company, products), comma-separated: recognised better.
    stt_vocabulary: str = ""
    # Volume of AURIX's voice on the laptop (0.1-1.0). Softer makes it easier to interrupt AURIX by voice.
    voice_volume: float = 0.9
    # Interrupt AURIX by saying "AURIX" or "stop" while it speaks.
    voice_barge_in: bool = True
    voice_stream_replies: bool = True  # start speaking after the first sentence instead of after the whole answer
    voice_tier: str = "fast"  # model tier for spoken turns: fast | standard | deep | auto (heavy questions escalate)
    voice_silence_ms: int = 600  # quiet after speech that ends a sentence

    # Weather for the HUD around the AURIX core and the `weather` tool (Open-Meteo, no key; only these
    # coordinates are sent). Set your own town: name plus latitude/longitude.
    weather_enabled: bool = True
    weather_place: str = "Gent"
    weather_latitude: float = 51.05
    weather_longitude: float = 3.72

    # Agents (M4 part 2): how many may work at once, and the highest budget one run may get.
    agents_max_parallel: int = 2
    agents_max_budget_eur: float = 2.0
    # Monitors: web pages AURIX checks for changes (no AI cost).
    monitors_enabled: bool = True
    # Conversation summaries into memory (M4 part 3): one small fast-model call per finished conversation.
    summaries_enabled: bool = True
    summaries_idle_minutes: int = 30
    # Webhooks (M4 part 3): external systems can trigger AURIX at /api/hooks/{id} with the hook's secret.
    webhooks_enabled: bool = True
    # MCP servers (M4 part 3): JSON file with external tool servers; empty = none.
    mcp_config: Path | None = Path("./mcp_servers.json")

    # Reminders and scheduled tasks (M4)
    scheduler_enabled: bool = True
    # A run missed while the laptop was off still happens if it is at most this many hours late.
    scheduler_catch_up_hours: float = 6.0
    # Say reminders (and "your task is done") aloud on the laptop when the voice is ready.
    reminders_speak: bool = True
    max_audio_mb: int = 20

    # Sandboxed file workspace that file tools may touch. Nothing outside it is reachable.
    workspace_dir: Path = Path("./data/workspace")

    # Built console (aurix/frontend/dist). When set and present, AURIX Core serves it at "/".
    static_dir: Path | None = None

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
