"""Sign the test accounts in, whatever each product needs.

    uv run -m harness.login <product>     sign in: a browser for OAuth products, a hidden prompt
                                       for products that issue a token; then check it connects
    uv run -m harness.login logout <product>
    uv run -m harness.login check <product>   which account the credential is for (via Claude Code)
    uv run -m harness.login status     every product: how it signs in, and whether it is

Credentials stay in the private folder (~/.config/thediagrambenchmark): OAuth tokens in
tokens/<product>.json, issued tokens in env under the product's `token_env` name.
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


def check_connection(product_id, product):
    """Connect with the stored credential and list the tools: nothing is created."""
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from harness.claude import mcp_token
    from harness.oauth import USER_AGENT

    async def connect():
        headers = {"User-Agent": USER_AGENT}
        if product["auth"] != "none":
            headers["Authorization"] = f"Bearer {mcp_token(product_id, product)}"
        async with httpx2.AsyncClient(headers=headers, timeout=60) as http:
            async with streamable_http_client(product["mcp_url"], http_client=http) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    return len((await session.list_tools()).tools)

    return asyncio.run(connect())


def import_from_claude_code(product_id, product):
    """Products whose MCP server admits only listed clients (Figma's): you connect the server
    in your own Claude Code (claude mcp add, then /mcp > Authenticate, as the test account),
    and the harness copies the access token Claude Code got. Sessions run in Claude Code, a
    listed client, so the token is used by the client it was issued to. The refresh token and
    client secret are not copied: the harness never acts as Claude Code's OAuth client. When
    the token nears expiry, authenticate again in Claude Code and re-run this."""
    import subprocess
    from harness import oauth
    name = product.get("claude_code_server", product_id)
    raw = subprocess.run(["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                         capture_output=True, text=True)
    if raw.returncode != 0:
        raise SystemExit("No Claude Code credentials in the keychain: connect the server in Claude Code first.")
    entries = json.loads(raw.stdout).get("mcpOAuth") or {}
    entry = next((v for k, v in entries.items() if k.split("|")[0] == name and v.get("accessToken")), None)
    if not entry:
        raise SystemExit(f"Claude Code has no sign-in for an MCP server named {name!r}. In Claude Code: "
                         f"claude mcp add --scope user --transport http {name} {product['mcp_url']}, "
                         f"then /mcp > {name} > Authenticate, signed in to the test account.")
    (PRIVATE_DIR / "tokens").mkdir(parents=True, exist_ok=True)
    (PRIVATE_DIR / "tokens").chmod(0o700)
    expires = entry["expiresAt"] / 1000 if entry.get("expiresAt") else None
    oauth._save(product_id, {"tokens": {"access_token": entry["accessToken"]}, "expires_at": expires,
                             "source": "copied from Claude Code's sign-in", "server_url": entry.get("serverUrl")})
    days = f", valid {round((expires - time.time()) / 86400)} more days" if expires else ""
    print(f"{product['name']}: token copied from Claude Code{days}. Check the account with: "
          f"uv run -m harness.login check {product_id}")


def login(product_id):
    from harness.run import load_products
    product = load_products()[product_id]
    if product["auth"] == "none":
        print(f"{product['name']}: no account, nothing to sign in.")
        return
    if product["auth"] == "claude_code":
        import_from_claude_code(product_id, product)
        return
    if product["auth"] == "oauth":
        from harness import oauth
        (PRIVATE_DIR / "tokens").mkdir(parents=True, exist_ok=True)
        (PRIVATE_DIR / "tokens").chmod(0o700)
        asyncio.run(oauth._login(product_id, product["mcp_url"]))
        return
    if product.get("token_help"):
        print(f"Create a token at {product['token_help']} (it's shown only once).")
    token = getpass.getpass(f"Paste the {product['name']} token, then press Enter (input hidden): ").strip()
    if not token:
        raise SystemExit("No token given, nothing changed.")
    if product.get("token_prefix") and not token.startswith(product["token_prefix"]):
        raise SystemExit(f"{product['name']} tokens start with {product['token_prefix']!r}: nothing changed.")
    set_env(product["token_env"], token)
    print(f"{product['name']}: token saved. Checking it connects…")
    print(f"{product['name']}: connected, {check_connection(product_id, product)} tools available.")


def logout(product_id):
    from harness.run import load_products
    product = load_products()[product_id]
    if product["auth"] in ("oauth", "claude_code"):
        path = PRIVATE_DIR / "tokens" / f"{product_id}.json"
        path.unlink(missing_ok=True)
    elif product["auth"] == "token":
        set_env(product["token_env"], None)
    print(f"{product['name']}: signed out here. Revoke the access in the product's own settings too, "
          "or delete the account, to make the old credential useless.")


def status():
    from harness.run import load_products
    for product_id, product in load_products().items():
        if product["auth"] == "none":
            state = "no account needed"
        elif product["auth"] == "claude_code":
            path = PRIVATE_DIR / "tokens" / f"{product_id}.json"
            expires = json.loads(path.read_text()).get("expires_at") if path.exists() else None
            state = ("not signed in" if not path.exists() else
                     "token from Claude Code" + (f", {round((expires - time.time()) / 86400)} days left" if expires else ""))
        elif product["auth"] == "oauth":
            path = PRIVATE_DIR / "tokens" / f"{product_id}.json"
            if not path.exists():
                state = "not signed in"
            else:
                expires = json.loads(path.read_text()).get("expires_at")
                state = "signed in" + (" (token refreshes itself)" if not expires or expires > time.time()
                                       else " (token expired, refreshes at next use)")
        else:
            state = "token saved" if private_env().get(product["token_env"]) else "no token"
        print(f"{product_id:12} {product['auth']:11} {state}")


def check(product_id):
    """Which account the stored credential is for, asked through the harness's own Claude Code
    (for products that admit only listed clients): the agent calls the product's who-am-I
    tool. Costs a few cents."""
    import tempfile
    from pathlib import Path
    from harness.claude import run_session
    from harness.run import load_products
    product = load_products()[product_id]
    out = Path(tempfile.mkdtemp(prefix="tdb-check-"))
    run_session("diagram-agent", product_id, product, [
        f"Use {product['name']}. Call its tool that says which account is signed in (for example whoami), "
        "then reply with the account's name, email and plan or seat, exactly as the tool returned them."],
        "claude-sonnet-5-5", out, max_turns=6)
    for line in (out / "transcript.jsonl").read_text().splitlines():
        event = json.loads(line)
        if event.get("type") == "result":
            print(event.get("result"))
    import shutil
    shutil.rmtree(out, ignore_errors=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["status"]:
        status()
    elif len(args) == 2 and args[0] == "check":
        check(args[1])
    elif len(args) == 2 and args[0] == "logout":
        logout(args[1])
    elif len(args) == 1 and args[0] not in ("logout", "status"):
        login(args[0])
    else:
        raise SystemExit(__doc__)
