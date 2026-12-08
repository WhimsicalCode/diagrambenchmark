"""What each product's MCP server offers the agent: its name and version, its instructions,
and every tool with its description and input schema, as the server itself reports them.

Taken through the harness's own MCP client (identifying as diagram-client) with the test
account's credential, once per product when a batch starts and again when it ends, so a
server that changed during the run window shows. The site compares it with what the agent
used ("declared against observed").

    uv run -m harness.servers <product>...    print a summary and save under scratch/
"""

import asyncio
import hashlib
import json
import sys
import time


async def _profile(url, headers):
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from harness.oauth import USER_AGENT
    async with httpx2.AsyncClient(headers={**headers, "User-Agent": USER_AGENT}, timeout=120) as http:
        async with streamable_http_client(url, http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                init = await session.initialize()
                tools, cursor = [], None
                while True:
                    from mcp import types
                    page = await session.list_tools(params=types.PaginatedRequestParams(cursor=cursor)) if cursor \
                        else await session.list_tools()
                    tools += [t.model_dump(mode="json", exclude_none=True) for t in page.tools]
                    cursor = getattr(page, "next_cursor", None) or getattr(page, "nextCursor", None)
                    if not cursor:
                        break
                return {"server_info": init.server_info.model_dump(mode="json", exclude_none=True),
                        "protocol_version": init.protocol_version,
                        "instructions": init.instructions,
                        "tools": tools}


def profile(product_id, product):
    """The server's self-description, with a fingerprint of it (tools and instructions), or
    the reason it couldn't be read."""
    from harness.claude import mcp_headers
    taken = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        found = asyncio.run(_profile(product["mcp_url"], mcp_headers(product_id, product)))
    except BaseException as error:  # a product that refuses the harness's own client
        if isinstance(error, KeyboardInterrupt):
            raise
        return {"product": product_id, "mcp_url": product["mcp_url"], "taken_at": taken,
                "error": f"{type(error).__name__}: {error}"[:500]}
    stable = json.dumps({"tools": found["tools"], "instructions": found["instructions"]}, sort_keys=True)
    return {"product": product_id, "mcp_url": product["mcp_url"], "taken_at": taken,
            "fingerprint": hashlib.sha256(stable.encode()).hexdigest(), **found}


def save_all(product_ids, products, folder, moment):
    """Each product's profile as <folder>/<product>-<moment>.json; returns {product: file name}."""
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for product_id in product_ids:
        p = profile(product_id, products[product_id])
        name = f"{product_id}-{moment}.json"
        (folder / name).write_text(json.dumps(p, indent=1))
        out[product_id] = name
        print(f"  server {product_id}: " + (f"{len(p['tools'])} tools, {p['server_info'].get('name')} "
                                            f"{p['server_info'].get('version')}" if "tools" in p else p["error"][:120]),
              flush=True)
    return out


if __name__ == "__main__":
    from harness.run import DATA_DIR, load_products
    save_all(sys.argv[1:], load_products(), DATA_DIR / "scratch" / "servers", time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
