"""FastAPI application factory and server entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from aurix import __version__
from aurix.api.routes import router
from aurix.config import Settings, get_settings
from aurix.core.orchestrator import Orchestrator
from aurix.db import Database
from aurix.llm.anthropic_provider import AnthropicProvider
from aurix.llm.base import LLMProvider
from aurix.tools.base import ToolRegistry
from aurix.tools.calculator import calculator_tool
from aurix.tools.clock import make_clock_tool
from aurix.tools.memory_tools import memory_tools
from aurix.tools.workspace import make_workspace_tools
from aurix.world.reports import make_report_tool
from aurix.world.science import make_science_tool


def build_registry(settings: Settings) -> ToolRegistry:
    reg = ToolRegistry()
    for tool in [
        calculator_tool,
        make_clock_tool(settings.timezone),
        *memory_tools,
        *make_workspace_tools(settings.workspace_dir),
        make_report_tool(settings.workspace_dir),
    ]:
        reg.register(tool)
    if settings.science_search_enabled:
        reg.register(make_science_tool(settings.openalex_mailto))
    return reg


def create_app(
    settings: Settings | None = None, provider: LLMProvider | None = None, registry: ToolRegistry | None = None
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
        app.state.db = db
        app.state.provider = prov
        app.state.tools = registry or build_registry(settings)
        app.state.orchestrator = Orchestrator(db, prov, app.state.tools, settings)
        yield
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
