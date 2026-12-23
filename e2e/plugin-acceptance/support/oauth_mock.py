import json
import tempfile
from pathlib import Path

import httpx

from jiuwenswarm.server.runtime.mcp import oauth_flow
from jiuwenswarm.server.runtime.mcp.credential import CredentialStore
from jiuwenswarm.server.runtime.mcp.oauth_flow import OAuthFlowManager

# Local mock provider + OAuth authorization server responses (no external network).
oauth_flow._PROVIDERS["sd-mock"] = {
    "mcp_url": "http://mock-mcp.local/mcp",
    "client_name": "SD Mock OAuth Client",
    "scope": "read",
}


def handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if request.method == "GET" and url.endswith("/.well-known/oauth-protected-resource"):
        return httpx.Response(200, json={"authorization_servers": ["http://mock-auth.local"]})
    if request.method == "GET" and url.endswith("/.well-known/oauth-authorization-server"):
        return httpx.Response(
            200,
            json={
                "authorization_endpoint": "http://mock-auth.local/authorize",
                "token_endpoint": "http://mock-auth.local/token",
                "registration_endpoint": "http://mock-auth.local/register",
                "response_types_supported": ["code"],
                "token_endpoint_auth_methods_supported": ["none"],
            },
        )
    if request.method == "POST" and url == "http://mock-auth.local/register":
        return httpx.Response(200, json={"client_id": "client-mock-1"})
    if request.method == "POST" and url == "http://mock-auth.local/token":
        form = request.content.decode()
        if "code=bad-code" in form:
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(
            200,
            json={
                "access_token": "tok-mock-1",
                "refresh_token": "ref-mock-1",
                "expires_in": 3600,
                "token_type": "Bearer",
                "scope": "read",
            },
        )
    return httpx.Response(404)


def client_factory():
    return httpx.Client(transport=httpx.MockTransport(handler))


def creds_tokens(ws: Path) -> dict:
    return CredentialStore(workspace_dir=ws).get_all("sd-mock")


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        mgr = OAuthFlowManager(workspace_dir=ws, http_client=client_factory)

        flow1 = mgr.start("sd-mock", "http://127.0.0.1:19000")
        auth = httpx.URL(flow1["auth_url"])
        assert flow1["auth_required"] is True
        assert auth.params.get("code_challenge_method") == "S256"
        assert auth.params.get("code_challenge")

        # Wrong state is rejected and writes no credential.
        try:
            mgr.complete({"flow": flow1["flow"], "state": "wrong", "code": "abc"})
            raise AssertionError("wrong state accepted")
        except oauth_flow.McpOAuthError:
            pass
        assert not creds_tokens(ws).get("OAUTH_ACCESS_TOKEN")

        # Unknown/late callback is rejected and writes no credential.
        flow2 = mgr.start("sd-mock", "http://127.0.0.1:19000")
        try:
            mgr.complete({"flow": "unknown-flow", "state": "late", "code": "abc"})
            raise AssertionError("late callback accepted")
        except oauth_flow.McpOAuthError:
            pass
        assert not creds_tokens(ws).get("OAUTH_ACCESS_TOKEN")

        # Valid callback succeeds and persists the token.
        state2 = httpx.URL(flow2["auth_url"]).params["state"]
        assert mgr.complete({"flow": flow2["flow"], "state": state2, "code": "good-code"}) is True
        creds = creds_tokens(ws)
        assert creds.get("OAUTH_ACCESS_TOKEN"), "token not persisted"
        assert creds.get("OAUTH_CLIENT_ID") == "client-mock-1"

        # Replaying the consumed flow is rejected and does not overwrite the token.
        try:
            mgr.complete({"flow": flow2["flow"], "state": state2, "code": "bad-code"})
            raise AssertionError("replay accepted")
        except oauth_flow.McpOAuthError:
            pass
        assert creds_tokens(ws).get("OAUTH_ACCESS_TOKEN") == "tok-mock-1"

        # Token exchange failure is rejected and preserves the old token.
        flow3 = mgr.start("sd-mock", "http://127.0.0.1:19000")
        state3 = httpx.URL(flow3["auth_url"]).params["state"]
        try:
            mgr.complete({"flow": flow3["flow"], "state": state3, "code": "bad-code"})
            raise AssertionError("bad code accepted")
        except oauth_flow.McpOAuthError:
            pass
        assert creds_tokens(ws).get("OAUTH_ACCESS_TOKEN") == "tok-mock-1"

        # Re-authorization replaces the token.
        flow4 = mgr.start("sd-mock", "http://127.0.0.1:19000")
        state4 = httpx.URL(flow4["auth_url"]).params["state"]
        assert mgr.complete({"flow": flow4["flow"], "state": state4, "code": "good-code"}) is True
        assert creds_tokens(ws).get("OAUTH_ACCESS_TOKEN") == "tok-mock-1"

    print(json.dumps({"scenario": "mock-oauth-lifecycle", "status": "passed"}))
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
