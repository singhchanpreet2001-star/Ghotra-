"""Ghotra TMS, read-only totals (0.15.0, ADR 0012).

The TMS exposes `GET /api/aurix/summary` when AURIX_READ_KEY is set there: counts and amounts only (trips,
revenue, open and late invoices, customers this year, fleet size, Atlas' open questions) — no names, addresses,
drivers or documents. AURIX sends the same key as a bearer token.

    python -m aurix.integrations.tms new-key --save    make a key and write AURIX_TMS_KEY into .env
    python -m aurix.integrations.tms test              fetch the summary once
"""

from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path
from typing import Any

import httpx

from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError


class TmsError(RuntimeError):
    pass


class TmsClient:
    def __init__(self, url: str, key: str, timeout: float = 15.0) -> None:
        self.url = url.rstrip("/")
        self.key = key
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.url and self.key)

    async def summary(self, client: httpx.AsyncClient | None = None) -> dict[str, Any]:
        if not self.configured:
            raise TmsError("the TMS is not connected (AURIX_TMS_URL and AURIX_TMS_KEY in .env)")
        if not self.url.startswith("https://") and "localhost" not in self.url and "127.0.0.1" not in self.url:
            raise TmsError("AURIX_TMS_URL must start with https://")
        own = client is None
        client = client or httpx.AsyncClient(timeout=self.timeout)
        try:
            r = await client.get(f"{self.url}/api/aurix/summary", headers={"Authorization": f"Bearer {self.key}"})
        except httpx.HTTPError as e:
            raise TmsError(f"the TMS is not reachable: {type(e).__name__}") from e
        finally:
            if own:
                await client.aclose()
        if r.status_code == 401:
            raise TmsError(
                "the TMS refused the key: AURIX_TMS_KEY (AURIX) and AURIX_READ_KEY (TMS hosting) must be equal"
            )
        if r.status_code == 404:
            raise TmsError("the TMS has no AURIX connection yet: update the TMS (merge to main and redeploy)")
        if r.status_code == 429:
            raise TmsError("the TMS blocked AURIX for 15 minutes after too many wrong keys")
        if r.status_code != 200:
            raise TmsError(f"the TMS answered HTTP {r.status_code}")
        return r.json()


async def _summary(args: dict[str, Any], ctx: ToolContext) -> str:
    tms: TmsClient | None = ctx.services.get("tms")
    if tms is None or not tms.configured:
        raise ToolError("the Ghotra TMS is not connected; the owner can connect it (see 'TMS koppelen' in the guide)")
    try:
        data = await tms.summary()
    except TmsError as e:
        raise ToolError(str(e)) from e
    return (
        "Ghotra TMS totals (trips by loading date, excluding cancelled; revenue = invoiced, excl. VAT; amounts in "
        "EUR):\n" + json.dumps(data, ensure_ascii=False)
    )


tms_tool = Tool(
    "tms_summary",
    "Current figures from the owner's transport management system (Ghotra TMS): trips today / this week / this "
    "month / last month / this year with their value and status, invoiced revenue, open and overdue invoices, "
    "number of customers this year, drivers and vehicles, Atlas' open questions. Totals only, no names.",
    {"type": "object", "properties": {}, "additionalProperties": False},
    PermissionLevel.AUTONOMOUS,
    _summary,
    "business",
)


def _cli() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "new-key":
        from aurix.security.auth import save_line

        key = secrets.token_urlsafe(32)
        env = Path(".env")
        if "--save" in sys.argv:
            save_line(env, "AURIX_TMS_KEY", key)
            print(f"AURIX_TMS_KEY staat nu in {env.resolve()}.")
        else:
            print("Zet dit in .env:  AURIX_TMS_KEY=" + key)
        print()
        print("Zet exact dezelfde sleutel bij je TMS in Vercel: project -> Settings -> Environment Variables")
        print("    naam:   AURIX_READ_KEY")
        print("    waarde: (de sleutel hieronder)")
        print()
        print("    " + key)
        print()
        print("Plak hem nooit in een chat.")
        return 0
    if len(sys.argv) >= 2 and sys.argv[1] == "test":
        import asyncio

        from aurix.config import get_settings

        st = get_settings()
        client = TmsClient(st.tms_url, st.tms_key.get_secret_value() if st.tms_key else "")
        try:
            data = asyncio.run(client.summary())
        except TmsError as e:
            print("Niet gelukt: " + str(e))
            return 1
        print(
            "Gelukt. Ritten deze maand: {} — omzet deze maand: €{}".format(
                data["ritten"]["dezeMaand"]["aantal"], data["omzetExclBtw"]["dezeMaand"]
            )
        )
        return 0
    print("usage: python -m aurix.integrations.tms new-key [--save] | test")
    return 2


if __name__ == "__main__":
    sys.exit(_cli())
