"""Launch ephemeral local services for browser acceptance checks. No provider calls."""
import json
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

import httpx
import uvicorn

from backend.gateway import create_app


@contextmanager
def serve(config):
    committed = set()

    def offline(request):
        if request.url.host == "tools.example.invalid" and request.url.path == "/records.read":
            if request.method == "POST":
                committed.add(json.loads(request.content)["operation_id"])
                raise httpx.ReadTimeout("synthetic lost response")
            if request.method == "GET" and request.url.params["operation_id"] in committed:
                return httpx.Response(200, json={"operation_id": request.url.params["operation_id"],
                                                "tool": "records.read", "status": "completed"})
        raise AssertionError("No provider traffic permitted")

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        app = create_app(config, transport=httpx.MockTransport(offline))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", proxy_headers=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("service failed to start")
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(5)


def main():
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        inbox, issuer, operator, agent = (secrets.token_hex(32) for _ in range(4))
        site = stack.enter_context(serve(dict(FB_MODE="site", FB_INBOX_TOKEN=inbox, DATA_DIR=root/"site")))
        gateway = stack.enter_context(serve(dict(
            FB_MODE="gateway", FB_WORKSPACE="release", FB_OPERATOR_TOKEN=operator,
            FB_ISSUER_TOKEN=issuer, FB_STRIPE_KEY="rk_test_" + secrets.token_hex(24),
            FB_TOOLS=json.dumps({name: {"url": "https://tools.example.invalid/" + name, "effect": effect,
                                       "version": "v1", "token": secrets.token_hex(32)} for name, effect in (
                ("tickets.update", "write"), ("records.read", "private_read"), ("email.send", "external"))}),
            FB_REFUND_AGENTS=json.dumps({"finance": secrets.token_hex(32)}),
            FB_AGENTS=json.dumps({"support": agent}), FB_DAILY_LIMIT_CENTS="10000", DATA_DIR=root/"gateway")))
        with httpx.Client(trust_env=False) as client:
            for identity, name, arguments in [
                ("release_tool", "tickets.update", {"ticket": 42, "state": "resolved"}),
                ("release_private", "records.read", {"record": 42}),
                ("release_send", "email.send", {"recipient": "ops@example.invalid", "template": "status"}),
            ]:
                scope = dict(grant_id=identity, run_id="case42", tool=name, arguments=arguments)
                client.post(gateway + "/v1/action-grants", headers={"Authorization": "Bearer " + issuer},
                            json=dict(scope, agent="support", max_calls=1, expires_at=int(time.time())+300)).raise_for_status()
                if name == "records.read":
                    response = client.post(gateway + "/v1/actions", headers={"Authorization": "Bearer " + agent},
                                           json=dict(scope, request_id="lost_receipt"))
                    assert response.raise_for_status().json()["status"] == "unknown"
            client.post(gateway + "/v1/grants", headers={"Authorization": "Bearer " + issuer}, json={
                "grant_id": "release_grant", "agent": "finance", "charge": "ch_release", "limit_cents": 1000,
                "expires_at": int(time.time())+300}).raise_for_status()
        env = dict(os.environ, TEST_INBOX=inbox, TEST_OPERATOR=operator,
                   SITE_URL=site, GATEWAY_URL=gateway, FIREBREAK_URL=site)
        for script in ("dashboard", "release"):
            subprocess.run(["node", f"frontend/tests/{script}.mjs"], env=env, check=True, timeout=70)


if __name__ == "__main__":
    main()
