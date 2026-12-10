"""OAuth for MCP servers that need a sign-in, owned by the harness, not the agent client.

`uv run -m harness.login <product>` signs the test account in once, in a browser.
After that, `access_token(<product>)` hands a valid token to each session and to the
read-back, refreshing it when it expires. Tokens live in <private dir>/tokens/, outside
the repository.
"""

import asyncio
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from harness.claude import PRIVATE_DIR

# A plain, generic name: it says what it is (an MCP client), not who runs it, and imitates
# no other app. Some servers refuse requests without a User-Agent (Mermaid's did).
USER_AGENT = "diagram-client"
CALLBACK_PORT = 33418


async def identify(request):
    """Name the harness on every request. The MCP library sends its OAuth discovery requests
    without a User-Agent, and some load balancers refuse those (Mermaid's answers 403)."""
    request.headers.setdefault("User-Agent", USER_AGENT)
REDIRECT_URI = f"http://127.0.0.1:{CALLBACK_PORT}/callback"


def _path(product_id):
    return PRIVATE_DIR / "tokens" / f"{product_id}.json"


def _load(product_id):
    path = _path(product_id)
    return json.loads(path.read_text()) if path.exists() else {}


def _save(product_id, data):
    path = _path(product_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1))
    path.chmod(0o600)


def access_token(product_id, server_url=None):
    data = _load(product_id)
    if not data.get("tokens"):
        raise SystemExit(f"{product_id}: not signed in. Run: uv run -m harness.login {product_id}")
    # refresh when under 30 minutes remain: a token that expires between two turns breaks the run
    if data.get("expires_at") and time.time() > data["expires_at"] - 1800:
        # one refresh at a time across processes (parallel batches of one product): a refresh
        # token is used once, so a second process refreshing with it gets a 400. Under the lock,
        # read the file again: another process may have refreshed it meanwhile.
        import fcntl
        lock_path = _path(product_id).with_suffix(".lock")
        with open(lock_path, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = _load(product_id)
            if data.get("expires_at") and time.time() > data["expires_at"] - 1800:
                data = _refresh(product_id, data)
    return data["tokens"]["access_token"]


def _refresh(product_id, data):
    tokens = data["tokens"]
    if not tokens.get("refresh_token"):
        how = ("authenticate again in Claude Code (/mcp), then run: uv run -m harness.login "
               if data.get("source", "").startswith("copied from Claude Code") else "run: uv run -m harness.login ")
        raise SystemExit(f"{product_id}: token expired; {how}{product_id}")
    form = {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
            "client_id": data["client_info"]["client_id"]}
    if data["client_info"].get("client_secret"):
        form["client_secret"] = data["client_info"]["client_secret"]
    if data.get("resource"):
        form["resource"] = data["resource"]
    request = urllib.request.Request(data["token_endpoint"], data=urllib.parse.urlencode(form).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded",
                                              "Accept": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        fresh = json.loads(response.read())
    fresh.setdefault("refresh_token", tokens["refresh_token"])
    data["tokens"] = fresh
    data["expires_at"] = time.time() + fresh["expires_in"] if fresh.get("expires_in") else None
    _save(product_id, data)
    return data


async def _login(product_id, server_url, client_metadata_url=None):
    """Sign in once in a browser. With client_metadata_url, the harness names itself by that URL
    (a client ID metadata document, which tldraw's sign-in requires: it has no registration
    endpoint); otherwise it registers as a new client (dynamic registration)."""
    from mcp import ClientSession
    from mcp.client.auth import OAuthClientProvider, TokenStorage
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.auth import AuthorizationCodeResult, OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
    import httpx2

    data = {}

    class Storage(TokenStorage):
        async def get_tokens(self):
            return None

        async def set_tokens(self, tokens: OAuthToken):
            data["tokens"] = tokens.model_dump(mode="json", exclude_none=True)
            data["expires_at"] = time.time() + tokens.expires_in if tokens.expires_in else None

        async def get_client_info(self):
            return OAuthClientInformationFull.model_validate(data["client_info"]) if "client_info" in data else None

        async def set_client_info(self, info: OAuthClientInformationFull):
            data["client_info"] = info.model_dump(mode="json", exclude_none=True)

    received = {}
    done = threading.Event()

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            received.update({k: v[0] for k, v in query.items()})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Signed in. You can close this tab.")
            done.set()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", CALLBACK_PORT), Callback)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    async def redirect(url):
        print(f"Opening the browser to sign in. If it doesn't open, visit:\n{url}")
        webbrowser.open(url)

    async def callback():
        await asyncio.get_running_loop().run_in_executor(None, done.wait, 600)
        if "code" not in received:
            raise SystemExit(f"Sign-in failed: {received}")
        # iss: servers that advertise it (tldraw's Clerk) have the library check it (RFC 9207)
        return AuthorizationCodeResult(code=received["code"], state=received.get("state"), iss=received.get("iss"))

    provider = OAuthClientProvider(
        server_url=server_url,
        client_metadata=OAuthClientMetadata(client_name="diagram-client",
                                            redirect_uris=[REDIRECT_URI],
                                            token_endpoint_auth_method="none"),
        storage=Storage(), redirect_handler=redirect, callback_handler=callback,
        client_metadata_url=client_metadata_url)
    async with httpx2.AsyncClient(auth=provider, timeout=60, headers={"User-Agent": USER_AGENT},
                                  event_hooks={"request": [identify]}) as http:
        async with streamable_http_client(server_url, http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                tools = await session.list_tools()
    server.shutdown()
    if "tokens" not in data:
        raise SystemExit(f"{product_id}: the server answered without asking to sign in, so no token was "
                         "saved (it may let anyone list its tools). Use the product's API key instead.")
    metadata = provider.context.oauth_metadata
    data["token_endpoint"] = str(metadata.token_endpoint) if metadata else None
    data["resource"] = provider.context.get_resource_url()
    _save(product_id, data)
    print(f"{product_id}: signed in, {len(tools.tools)} tools available.")


if __name__ == "__main__":
    print("This is now: uv run -m harness.login <product>")
    if len(sys.argv) == 3 and sys.argv[1] == "login":
        from harness.login import login
        login(sys.argv[2])
