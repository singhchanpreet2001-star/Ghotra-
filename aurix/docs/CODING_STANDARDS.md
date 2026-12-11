# Coding standards

## General
- Small, replaceable modules with explicit interfaces (`LLMProvider`, `Tool`, services). No module reaches into another's internals.
- No simulated capabilities: a feature is either implemented and tested, or absent from the UI and reported as "not built" by `/api/status`.
- Every consequential action is audited. Every tool declares a permission level; when in doubt, choose the higher level.
- Secrets only via environment/`.env`; typed `SecretStr`; never logged, stored in the DB, returned by the API or put in prompts.
- External content is untrusted: wrap it with `wrap_untrusted()` before it reaches a model.

## Python (backend)
- Python ≥ 3.11, async throughout, type hints on public functions.
- `ruff check` and `ruff format` clean (config in `pyproject.toml`).
- Pydantic models at the HTTP boundary; SQLAlchemy 2 typed ORM; portable column types (PostgreSQL + SQLite).
- Model calls only through the official `anthropic` SDK inside `aurix/llm/`; nothing else imports it.
- Tools raise `ToolError` for failures the model should see; unexpected exceptions are logged and returned as a generic error.
- Tests with pytest; new tools and endpoints need tests, including the refusal/negative paths.

## TypeScript (console)
- Strict TypeScript; `npm run build` must pass.
- All API calls through `src/api.ts` (typed).
- Render model output as text, never as HTML.
- Keyboard accessible; respect `prefers-reduced-motion`.

## Git
- Branch per milestone/feature; meaningful commits (`area: what and why`).
- Update CHANGELOG.md, TESTING.md (verification log) and ROADMAP.md with each milestone.

## Architecture decisions
Record significant choices as ADRs in `docs/adr/NNNN-title.md`: context, decision, alternatives, consequences.
