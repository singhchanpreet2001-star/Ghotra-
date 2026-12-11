# Operating cost estimate

Target: **€50–100 per month**. AURIX's default hard cap is **€60/month** of model spend (`AURIX_MONTHLY_BUDGET_EUR`); raise it only deliberately. Also set a spend limit in the Anthropic Console as a second safety net.

Prices are Anthropic list prices (USD per million tokens, Nov 2026); EUR at 0.92. Re-check before relying on them.

| Model (tier) | Input | Output | Cache read |
|---|---|---|---|
| Claude Haiku 5.5 (fast) | $0.10 | $0.50 | ~$0.01 |
| Claude Sonnet 5.5 (standard) | $2.00 | $10.00 | $0.10 |
| Claude Opus 5.5 (deep) | $4.00 | $20.00 | $0.20 |

## Usage assumptions

Personal + business use, ~40 turns/day (≈1,200/month): 25 % fast, 65 % standard, 10 % deep. A standard turn averages ~1.6 model calls (tool use), ~7K input tokens per call of which ~70 % is served from the prompt cache after the first call, and ~700 output tokens.

## Monthly estimate

| Item | Estimate (€/month) | Notes |
|---|---|---|
| Standard tier conversation | 18–28 | ~780 turns |
| Deep tier (analysis, planning, code) | 8–15 | ~120 turns, longer outputs |
| Fast tier | < 1 | |
| Research (M2): web search tool + reading pages | 8–20 | Web search: USD 10 per 1,000 searches (counted by AURIX at USD 0.01 each) plus the tokens of results and pages read; ~30 reports/month. Caps: `AURIX_WEB_MAX_SEARCHES_PER_CALL`, `AURIX_WEB_FETCH_MAX_TOKENS` |
| Embeddings (M2) | 0 | local model |
| Speech-to-text / wake word / Dutch & English TTS (M3) | 0 | local (faster-whisper, openWakeWord, Piper) |
| Punjabi TTS (M3) | 0–5 | local option or a cloud voice; to be evaluated |
| Electricity for an always-on mini PC (M5) | 3–5 | ~12 W average |
| Off-site encrypted backups | ~1 | e.g. object storage, a few GB |
| VPN (Tailscale personal) | 0 | |
| **Total** | **≈ €40–75** | within budget, with headroom |

## Levers if spend runs high
1. Lower `AURIX_DEFAULT_TIER` routing share or tighten the deep-tier heuristic.
2. Lower effort per tier.
3. Use the Batch API (50 % cheaper) for non-urgent background work such as nightly summaries (M4).
4. Shorter retained history per conversation (summaries instead of full transcripts, M2).

## Not budgeted (needs explicit approval)
New hardware (GPU for local LLMs: not needed for the plan above), paid search APIs, cloud TTS beyond free tiers, an OpenAI subscription. OpenAI is not required by the current design; it can be added behind the provider interface if a specific capability justifies it.
