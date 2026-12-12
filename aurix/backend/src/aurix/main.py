"""FastAPI application factory and server entry point."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from aurix import __version__
from aurix.agents.service import AgentService
from aurix.agents.tools import agent_tools
from aurix.api.routes import router
from aurix.automation.monitor_tools import monitor_tools
from aurix.automation.monitors import MonitorService
from aurix.automation.push import PushService
from aurix.automation.scheduler import Scheduler, TaskOutcome
from aurix.automation.tools import automation_tools
from aurix.automation.webhooks import WebhookService
from aurix.backup import BackupScheduler
from aurix.business.service import BusinessService
from aurix.business.tools import business_tools
from aurix.config import Settings, get_settings
from aurix.core.orchestrator import Orchestrator
from aurix.db import Database
from aurix.integrations.mail import MailClient
from aurix.integrations.mail_tools import mail_tools
from aurix.integrations.mailhub import MailHub
from aurix.integrations.mcp_client import MCPManager
from aurix.integrations.outlook import OutlookClient
from aurix.integrations.tms import TmsClient, tms_tool
from aurix.llm.anthropic_provider import AnthropicProvider
from aurix.llm.base import LLMProvider
from aurix.memory.embeddings import EmbeddingService
from aurix.memory.service import MemoryService
from aurix.memory.summaries import SummaryService
from aurix.security import audit
from aurix.security.devices import DeviceService
from aurix.tools.base import ToolRegistry
from aurix.tools.calculator import calculator_tool
from aurix.tools.clock import make_clock_tool
from aurix.tools.memory_tools import memory_tools
from aurix.tools.workspace import make_workspace_tools
from aurix.voice.listener import VoiceListener, VoiceReply
from aurix.voice.service import VoiceService
from aurix.world.reports import make_report_tool
from aurix.world.science import make_science_tool
from aurix.world.weather import WeatherService, make_weather_tool


def weather_service(settings: Settings) -> WeatherService:
    return WeatherService(
        settings.weather_place,
        settings.weather_latitude,
        settings.weather_longitude,
        settings.timezone,
        enabled=settings.weather_enabled,
    )


def build_registry(settings: Settings, weather: WeatherService | None = None) -> ToolRegistry:
    reg = ToolRegistry()
    for tool in [
        calculator_tool,
        make_clock_tool(settings.timezone),
        *memory_tools,
        *make_workspace_tools(settings.workspace_dir),
        make_report_tool(settings.workspace_dir),
        *automation_tools,
        *agent_tools,
        *monitor_tools,
        *business_tools,
        *mail_tools,
        tms_tool,
    ]:
        reg.register(tool)
    if settings.science_search_enabled:
        reg.register(make_science_tool(settings.openalex_mailto))
    if settings.weather_enabled:
        reg.register(make_weather_tool(weather or weather_service(settings)))
    return reg


VOICE_THREAD_MINUTES = 15


async def voice_turn(app: FastAPI, text: str, language: str, say: Callable[[str], None] | None = None) -> VoiceReply:
    """Run a spoken command as a normal turn, continuing the voice conversation if it is recent. `say` receives
    the reply text while the model writes it, so the listener can start speaking after the first sentence."""
    from datetime import UTC, datetime, timedelta

    from aurix.core.orchestrator import BudgetExceeded, ConversationBusy
    from aurix.db import Conversation
    from aurix.llm.costs import record_usage  # noqa: F401 - usage is recorded by the orchestrator

    orch = app.state.orchestrator
    cid = app.state.voice_conversation
    if cid:
        async with app.state.db.sessionmaker() as s:
            conv = await s.get(Conversation, cid)
            updated = conv.updated_at if conv else None
            if updated is not None and updated.tzinfo is None:
                updated = updated.replace(tzinfo=UTC)
            if conv is None or updated is None or datetime.now(UTC) - updated > timedelta(minutes=VOICE_THREAD_MINUTES):
                cid = None
    from aurix.llm.router import voice_tier

    tier = voice_tier(text, app.state.settings)  # the quick model, unless the question is clearly heavy

    async def emit(event: dict) -> None:
        if say and event.get("type") == "text":
            say(event.get("text") or "")

    try:
        result = await orch.send(text, cid, tier=tier, emit=emit if say else None, spoken_language=language)
    except ConversationBusy:
        return VoiceReply("", language, notice="busy")
    except BudgetExceeded as e:
        return VoiceReply(str(e), "en", notice="error")
    if cid is None:
        async with app.state.db.sessionmaker() as s:
            conv = await s.get(Conversation, result.conversation_id)
            if conv is not None:
                conv.title = "🎙 " + conv.title
                await s.commit()
    app.state.voice_conversation = result.conversation_id
    lang = language if language in ("nl", "en", "pa") else (result.language or "nl")
    if result.state == "awaiting_approval":
        return VoiceReply(result.reply or "", lang, notice="approval")
    if result.reply is None and result.notice:
        return VoiceReply("", lang, notice="error")
    return VoiceReply(result.reply or "", lang)


async def run_scheduled_task(app: FastAPI, job) -> TaskOutcome:
    """A scheduled task runs as a normal turn in its own conversation: same tools, same approvals."""
    from sqlalchemy import func, select

    from aurix.agents.service import AgentError
    from aurix.core.orchestrator import BudgetExceeded
    from aurix.db import UsageRecord

    if job.agent:
        try:
            run = await app.state.agents.start(job.agent, job.text, created_by="scheduler", job_id=job.id, wait=True)
        except AgentError as e:
            return TaskOutcome("error", None, str(e))
        out = {"done": "done", "awaiting_approval": "awaiting_approval", "budget": "budget"}.get(run.status, "error")
        return TaskOutcome(out, run.conversation_id, run.result or run.notice or "", run.spent_eur)
    try:
        r = await app.state.orchestrator.send(job.text, None, scheduled_task=job.title)
    except BudgetExceeded as e:
        return TaskOutcome("budget", None, str(e))
    async with app.state.db.sessionmaker() as s:
        usd = (
            await s.execute(
                select(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).where(
                    UsageRecord.conversation_id == r.conversation_id
                )
            )
        ).scalar_one()
    cost = float(usd) * app.state.settings.usd_to_eur
    if r.state == "awaiting_approval":
        return TaskOutcome("awaiting_approval", r.conversation_id, r.reply or "", cost)
    if r.reply:
        return TaskOutcome("done", r.conversation_id, r.reply, cost)
    return TaskOutcome("error", r.conversation_id, r.notice or "no answer", cost)


async def run_webhook_task(app: FastAPI, title: str, text: str) -> str | None:
    """A webhook event handled by AURIX itself: a normal turn in a new conversation; the result as notification."""
    r = await app.state.orchestrator.send(text, None, scheduled_task=title, conversation_title=title)
    if r.state == "awaiting_approval":
        body = "Wacht op jouw goedkeuring."
    else:
        body = (r.reply or r.notice or "geen antwoord")[:600]
    await app.state.scheduler.notify("task", title, body, r.conversation_id)
    return r.conversation_id


async def announce(app: FastAPI, text: str, language: str, fallback: str) -> bool:
    """Say something on the laptop (reminders, finished tasks) when the voice is ready and allowed to."""
    if not app.state.settings.reminders_speak:
        return False
    return await app.state.listener.announce(text, language, fallback)


def create_app(
    settings: Settings | None = None,
    provider: LLMProvider | None = None,
    registry: ToolRegistry | None = None,
    embeddings: EmbeddingService | None = None,
    voice: VoiceService | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_url)
        added = await db.create_all()
        if added:
            logging.getLogger("aurix").info("database upgraded: added columns %s", ", ".join(added))
        key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None
        prov = provider or AnthropicProvider(key, refusal_fallbacks=settings.refusal_fallbacks)
        app.state.settings = settings
        app.state.started_at = datetime.now(UTC).isoformat()
        app.state.started_monotonic = time.time()
        app.state.db = db
        app.state.provider = prov
        app.state.weather = weather_service(settings)
        app.state.tools = registry or build_registry(settings, app.state.weather)
        emb = embeddings or EmbeddingService(
            settings.embedding_model, settings.embedding_cache_dir, enabled=settings.semantic_memory
        )
        app.state.embeddings = emb
        app.state.orchestrator = Orchestrator(db, prov, app.state.tools, settings, emb)
        app.state.business = BusinessService(db)
        app.state.orchestrator.services["business"] = app.state.business

        def _secret(v) -> str:
            return v.get_secret_value() if v else ""

        app.state.mail = MailHub(
            [
                (
                    "1",
                    MailClient(
                        settings.mail_user,
                        _secret(settings.mail_password),
                        settings.mail_imap_host,
                        settings.mail_imap_port,
                    ),
                ),
                (
                    "2",
                    MailClient(
                        settings.mail_user_2,
                        _secret(settings.mail_password_2),
                        settings.mail_imap_host_2,
                        settings.mail_imap_port,
                    ),
                ),
                (
                    "o",
                    OutlookClient(settings.outlook_client_id, settings.outlook_token_file)
                    if settings.outlook_client_id
                    else None,
                ),
            ]
        )
        app.state.tms = TmsClient(settings.tms_url, settings.tms_key.get_secret_value() if settings.tms_key else "")
        app.state.orchestrator.services["mail"] = app.state.mail
        app.state.orchestrator.services["tms"] = app.state.tms

        async def audit_event(action: str, detail: dict) -> None:
            async with db.sessionmaker() as s:
                await audit.record(s, "aurix", action, None, detail)

        async def prepare_semantic_memory() -> None:
            await emb.wait_ready()
            if emb.ready:
                async with db.sessionmaker() as s:
                    n = await MemoryService(s, emb).backfill()
                if n:
                    logging.getLogger("aurix").info("semantic memory: indexed %d memories", n)

        emb.start()
        background = asyncio.create_task(prepare_semantic_memory())
        backups = BackupScheduler(settings, audit_event)
        app.state.backups = backups
        backups.start()

        vs = voice or VoiceService(
            settings.stt_model,
            {"nl": settings.tts_voice_nl, "en": settings.tts_voice_en, "pa": settings.tts_voice_pa},
            settings.voice_cache_dir,
            enabled=settings.voice_enabled,
            stt_model_pa=settings.stt_model_pa,
            prefer=settings.voice_language,
            vocabulary=settings.stt_vocabulary,
            beam=settings.stt_beam,
        )
        app.state.voice = vs
        app.state.voice_conversation = None
        app.state.listener = VoiceListener(
            vs,
            lambda text, lang, say=None: voice_turn(app, text, lang, say),
            follow_up_seconds=settings.voice_follow_up_seconds,
            input_device=settings.voice_input_device,
            on_event=audit_event,
            barge_in=settings.voice_barge_in,
            volume=settings.voice_volume,
            stream_replies=settings.voice_stream_replies,
            silence_ms=settings.voice_silence_ms,
        )
        vs.start()

        async def autostart_listener() -> None:
            await vs.wait_ready()
            if settings.voice_listen and vs.ready:
                try:
                    await app.state.listener.start()
                except Exception as e:
                    app.state.listener.status.error = f"{type(e).__name__}: {e}"
                    logging.getLogger("aurix").warning("voice listener could not start: %s", e)

        voice_task = asyncio.create_task(autostart_listener())

        scheduler = Scheduler(
            db,
            settings.timezone,
            run_task=lambda job: run_scheduled_task(app, job),
            announce=lambda text, lang, fallback: announce(app, text, lang, fallback),
            catch_up_hours=settings.scheduler_catch_up_hours,
            enabled=settings.scheduler_enabled,
        )
        app.state.scheduler = scheduler
        app.state.devices = DeviceService(db)
        push = PushService(db, settings.push_key_file, settings.push_contact, enabled=settings.push_enabled)
        push.start()
        app.state.push = push
        scheduler.on_notify = push.on_notification
        app.state.orchestrator.services["scheduler"] = scheduler

        async def notify(kind: str, title: str, body: str, conversation_id: str | None = None) -> None:
            await scheduler.notify(kind, title, body, conversation_id)

        agents = AgentService(
            db,
            app.state.orchestrator,
            settings.usd_to_eur,
            notify,
            max_parallel=settings.agents_max_parallel,
            max_budget_eur=settings.agents_max_budget_eur,
        )
        await agents.recover()
        app.state.agents = agents
        app.state.orchestrator.services["agents"] = agents
        monitors = MonitorService(db, lambda k, t, b: notify(k, t, b), enabled=settings.monitors_enabled)
        app.state.monitors = monitors
        app.state.orchestrator.services["monitors"] = monitors
        app.state.summaries = SummaryService(
            db,
            prov,
            settings.model_fast,
            settings.usd_to_eur,
            settings.monthly_budget_eur,
            enabled=settings.summaries_enabled,
            idle_minutes=settings.summaries_idle_minutes,
            embeddings=emb,
        )

        async def hook_agent(agent: str, text: str, created_by: str) -> str | None:
            run = await agents.start(agent, text, created_by=created_by)
            return run.conversation_id

        app.state.webhooks = WebhookService(
            db,
            notify,
            lambda title, text: run_webhook_task(app, title, text),
            hook_agent,
            enabled=settings.webhooks_enabled,
        )
        app.state.mcp = MCPManager(app.state.tools, settings.mcp_config)
        try:
            await app.state.mcp.start()
        except Exception as e:  # never block startup on an external server
            logging.getLogger("aurix").warning("MCP servers could not all start: %s", e)
        scheduler.start()
        monitors.start()
        app.state.summaries.start()
        yield
        await app.state.summaries.stop()
        await app.state.webhooks.stop()
        await app.state.mcp.stop()
        await monitors.stop()
        await agents.stop()
        await scheduler.stop()
        voice_task.cancel()
        await app.state.listener.stop()
        background.cancel()
        await backups.stop()
        await db.dispose()

    app = FastAPI(title="AURIX Core", version=__version__, lifespan=lifespan)
    app.dependency_overrides[get_settings] = lambda: settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Log the full traceback on the server; give the console a readable message instead of a bare 500.
        logging.getLogger("aurix").exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": f"Internal error ({type(exc).__name__}: {exc}). See the AURIX server window."},
        )

    app.include_router(router)
    if settings.static_dir and (settings.static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="console")
    return app


def run() -> None:
    import uvicorn

    s = get_settings()
    uvicorn.run(create_app(s), host=s.host, port=s.port)


if __name__ == "__main__":
    run()
