"""Scholarly literature search: OpenAlex (all fields) and arXiv (preprints).

Both are free public APIs without keys. Results are metadata and abstracts, wrapped as untrusted data.
"""

from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET  # noqa: S405 - arXiv Atom feed over HTTPS; expat refuses external entities
from typing import Any

import httpx

from aurix.security.permissions import PermissionLevel
from aurix.security.untrusted import wrap_untrusted
from aurix.tools.base import Tool, ToolContext, ToolError

OPENALEX_URL = "https://api.openalex.org/works"
ARXIV_URL = "https://export.arxiv.org/api/query"
_ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
USER_AGENT = "AURIX/0.2 (personal research assistant)"


def _abstract_from_index(index: dict[str, list[int]] | None) -> str:
    if not index:
        return ""
    words: dict[int, str] = {}
    for word, positions in index.items():
        for p in positions:
            words[p] = word
    return " ".join(words[i] for i in sorted(words))


def parse_openalex(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for w in data.get("results") or []:
        authors = [(a.get("author") or {}).get("display_name") for a in (w.get("authorships") or []) if a.get("author")]
        loc = w.get("primary_location") or {}
        out.append(
            {
                "source": "OpenAlex",
                "title": w.get("display_name") or w.get("title") or "(untitled)",
                "authors": [a for a in authors if a],
                "year": w.get("publication_year"),
                "venue": ((loc.get("source") or {}).get("display_name")) if loc else None,
                "doi": w.get("doi"),
                "url": w.get("doi") or loc.get("landing_page_url") or w.get("id"),
                "cited_by": w.get("cited_by_count"),
                "open_access": (w.get("open_access") or {}).get("is_oa"),
                "abstract": _abstract_from_index(w.get("abstract_inverted_index")),
            }
        )
    return out


def parse_arxiv(xml_text: str) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(xml_text)  # noqa: S314 - see import note
    except ET.ParseError as e:
        raise ToolError(f"arXiv returned unreadable data: {e}") from e
    out = []
    for e in root.findall("a:entry", _ATOM):

        def t(tag: str, el: ET.Element = e) -> str:
            node = el.find(tag, _ATOM)
            return " ".join((node.text or "").split()) if node is not None else ""

        out.append(
            {
                "source": "arXiv",
                "title": t("a:title") or "(untitled)",
                "authors": [" ".join((n.text or "").split()) for n in e.findall("a:author/a:name", _ATOM)],
                "year": (t("a:published") or "")[:4] or None,
                "venue": "arXiv preprint (not peer reviewed)",
                "doi": t("arxiv:doi") or None,
                "url": t("a:id"),
                "cited_by": None,
                "open_access": True,
                "abstract": t("a:summary"),
            }
        )
    return out


def format_results(query: str, results: list[dict[str, Any]], errors: list[str]) -> str:
    lines = [f"Scholarly search for: {query}", ""]
    for i, r in enumerate(results, start=1):
        authors = ", ".join(r["authors"][:3]) + (" et al." if len(r["authors"]) > 3 else "")
        meta = [str(x) for x in (r["year"], r["venue"]) if x]
        if r["cited_by"] is not None:
            meta.append(f"cited by {r['cited_by']}")
        lines.append(f"[{i}] {r['title']}")
        lines.append(f"    {authors or 'unknown authors'} | {' | '.join(meta)} | via {r['source']}")
        lines.append(f"    {r['url']}")
        if r["abstract"]:
            abstract = r["abstract"]
            lines.append("    Abstract: " + (abstract[:700] + "..." if len(abstract) > 700 else abstract))
        lines.append("")
    if not results:
        lines.append("No results.")
    for err in errors:
        lines.append(f"Note: {err}")
    return "\n".join(lines)


def make_science_tool(mailto: str = "", transport: httpx.AsyncBaseTransport | None = None) -> Tool:
    async def handle(args: dict[str, Any], _ctx: ToolContext) -> str:
        query = str(args.get("query") or "").strip()
        if not query:
            raise ToolError("query is empty")
        limit = max(1, min(int(args.get("limit") or 5), 10))
        sources = args.get("sources") or ["openalex", "arxiv"]
        params: dict[str, Any] = {"search": query, "per-page": limit}
        if args.get("from_year"):
            params["filter"] = f"from_publication_date:{int(args['from_year'])}-01-01"
        if mailto:
            params["mailto"] = mailto

        async with httpx.AsyncClient(
            timeout=20, headers={"User-Agent": USER_AGENT}, transport=transport, follow_redirects=True
        ) as client:

            async def openalex() -> list[dict[str, Any]]:
                r = await client.get(OPENALEX_URL, params=params)
                r.raise_for_status()
                return parse_openalex(r.json())

            async def arxiv() -> list[dict[str, Any]]:
                r = await client.get(
                    ARXIV_URL,
                    params={"search_query": f"all:{query}", "max_results": limit, "sortBy": "relevance"},
                )
                r.raise_for_status()
                return parse_arxiv(r.text)

            jobs = {"openalex": openalex, "arxiv": arxiv}
            names = [n for n in jobs if n in sources]
            if not names:
                raise ToolError("choose at least one source: openalex, arxiv")
            outcomes = await asyncio.gather(*(jobs[n]() for n in names), return_exceptions=True)

        results: list[dict[str, Any]] = []
        errors: list[str] = []
        for name, res in zip(names, outcomes, strict=True):
            if isinstance(res, BaseException):
                errors.append(f"{name} search failed ({type(res).__name__}); its results are missing.")
            else:
                results.extend(res)
        if not results and errors:
            raise ToolError(" ".join(errors))
        return wrap_untrusted(format_results(query, results, errors), "OpenAlex/arXiv search results")

    return Tool(
        name="science_search",
        description=(
            "Search scholarly literature: OpenAlex (peer-reviewed papers in all fields, with citation counts) and "
            "arXiv (preprints, not peer reviewed). Returns titles, authors, year, venue, link and abstract. "
            "Use for scientific or academic questions; cite the papers you rely on."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search terms, preferably in English"},
                "limit": {"type": "integer", "description": "Results per source, 1-10 (default 5)"},
                "sources": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["openalex", "arxiv"]},
                    "description": "Which sources to search (default both)",
                },
                "from_year": {"type": "integer", "description": "Only works published in or after this year"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        level=PermissionLevel.AUTONOMOUS,
        handler=handle,
        category="world",
    )
