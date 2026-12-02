"""Sign the test accounts in, whatever each tool needs.

    uv run -m harness.login <tool>     sign in: a browser for OAuth tools, a hidden prompt
                                       for tools that issue a token; then check it connects
    uv run -m harness.login logout <tool>
    uv run -m harness.login status     every tool: how it signs in, and whether it is

Credentials stay in the private folder (~/.config/thediagrambenchmark): OAuth tokens in
tokens/<tool>.json, issued tokens in env under the tool's `token_env` name.
"""

import asyncio
import getpass
import json
import sys
import time

from harness.claude import PRIVATE_DIR, private_env


def set_env(name, value):
    """Write NAME=value to the private env file, replacing any earlier line for it."""
    path = PRIVATE_DIR / "env"
    PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
    PRIVATE_DIR.chmod(0o700)
    lines = [l for l in (path.read_text().splitlines() if path.exists() else []) if not l.startswith(f"{name}=")]
    if value is not None:
        lines.append(f"{name}={value}")
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o600)


def check_connection(tool_id, tool):
    """Connect with the stored credential and list the tools: nothing is created."""
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from harness.claude import mcp_token
    from harness.oauth import USER_AGENT

    async def connect():
        headers = {"User-Agent": USER_AGENT}
        if tool["auth"] != "none":
            headers["Authorization"] = f"Bearer {mcp_token(tool_id, tool)}"
        async with httpx2.AsyncClient(headers=headers, timeout=60) as http:
            async with streamable_http_client(tool["mcp_url"], http_client=http) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    return len((await session.list_tools()).tools)

    return asyncio.run(connect())


def login(tool_id):
    from harness.run import load_tools
    tool = load_tools()[tool_id]
    if tool["auth"] == "none":
        print(f"{tool['name']}: no account, nothing to sign in.")
        return
    if tool["auth"] == "oauth":
        from harness import oauth
        (PRIVATE_DIR / "tokens").mkdir(parents=True, exist_ok=True)
        (PRIVATE_DIR / "tokens").chmod(0o700)
        asyncio.run(oauth._login(tool_id, tool["mcp_url"]))
        return
    if tool.get("token_help"):
        print(f"Create a token at {tool['token_help']} (it's shown only once).")
    token = getpass.getpass(f"Paste the {tool['name']} token, then press Enter (input hidden): ").strip()
    if not token:
        raise SystemExit("No token given, nothing changed.")
    if tool.get("token_prefix") and not token.startswith(tool["token_prefix"]):
        raise SystemExit(f"{tool['name']} tokens start with {tool['token_prefix']!r}: nothing changed.")
    set_env(tool["token_env"], token)
    print(f"{tool['name']}: token saved. Checking it connects…")
    print(f"{tool['name']}: connected, {check_connection(tool_id, tool)} tools available.")


def logout(tool_id):
    from harness.run import load_tools
    tool = load_tools()[tool_id]
    if tool["auth"] == "oauth":
        path = PRIVATE_DIR / "tokens" / f"{tool_id}.json"
        path.unlink(missing_ok=True)
    elif tool["auth"] == "token":
        set_env(tool["token_env"], None)
    print(f"{tool['name']}: signed out here. Revoke the access in the tool's own settings too, "
          "or delete the account, to make the old credential useless.")


def status():
    from harness.run import load_tools
    for tool_id, tool in load_tools().items():
        if tool["auth"] == "none":
            state = "no account needed"
        elif tool["auth"] == "oauth":
            path = PRIVATE_DIR / "tokens" / f"{tool_id}.json"
            if not path.exists():
                state = "not signed in"
            else:
                expires = json.loads(path.read_text()).get("expires_at")
                state = "signed in" + (" (token refreshes itself)" if not expires or expires > time.time()
                                       else " (token expired, refreshes at next use)")
        else:
            state = "token saved" if private_env().get(tool["token_env"]) else "no token"
        print(f"{tool_id:12} {tool['auth']:6} {state}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["status"]:
        status()
    elif len(args) == 2 and args[0] == "logout":
        logout(args[1])
    elif len(args) == 1 and args[0] not in ("logout", "status"):
        login(args[0])
    else:
        raise SystemExit(__doc__)
