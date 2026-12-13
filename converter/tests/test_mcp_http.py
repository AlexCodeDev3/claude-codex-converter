"""An opt-in Streamable HTTP check. Binds only a random local port, using synthetic data."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import unittest

from test_converter import Fixture, codex_cli


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_body(self, status, content=b""):
        self.send_response(status)
        if content:
            self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(content)))
        self.end_headers()
        if content:
            self.wfile.write(content)

    def do_GET(self):
        self.send_body(405)

    def do_POST(self):
        if self.path != "/mcp":
            return self.send_body(404)
        length = int(self.headers.get("Content-Length", "0"))
        if length < 1 or length > 65536:
            return self.send_body(400)
        request = json.loads(self.rfile.read(length))
        method = request.get("method")
        if "id" not in request:
            return self.send_body(202)
        auth_ok = (self.headers.get("Authorization") == "Bearer fixture-value"
                   and self.headers.get("X-Test-Client") == "local"
                   and self.headers.get("X-Api-Key") == "second-value")
        self.server.calls.append((method, auth_ok))
        response = {"jsonrpc":"2.0", "id":request["id"]}
        if method=="initialize":
            response["result"] = {"protocolVersion":request["params"]["protocolVersion"],
                                  "serverInfo":{"name":"local-echo","version":"1.0.0"},
                                  "capabilities":{"tools":{}}}
        elif method=="tools/list":
            response["result"] = {"tools":[{"name":"salut", "description":"Local test",
                                            "inputSchema":{"type":"object","properties":{}}}]}
        elif method=="tools/call":
            response["result"] = {"content":[{"type":"text","text":"Salut!" if auth_ok else "Missing header"}]}
        elif method=="ping":
            response["result"] = {}
        else:
            response["error"] = {"code":-32601, "message":"Unknown method"}
        self.send_body(200, json.dumps(response).encode())


@unittest.skipUnless(os.environ.get("TEST_CODEX") == "1" and codex_cli.locate(),
                     "Test opțional cu Codex CLI și un server local.")
class HttpRuntime(Fixture):
    def test_codex_sends_runtime_headers_only_after_install(self):
        with ThreadingHTTPServer(("127.0.0.1",0), Handler) as server:
            server.calls = []
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                self.check_client(server)
            finally:
                server.shutdown()
                worker.join(timeout=3)

    def check_client(self, server):
        endpoint = "http://127.0.0.1:%s/mcp" % server.server_port
        self.file(".claude-plugin/plugin.json", {"name":"demo-http","description":"MCP HTTP test"})
        self.file(".mcp.json", {"mcpServers":{"ccweb":{
            "type":"http","url":endpoint,
            "headers":{"Authorization":"Bearer ${CC_DEMO_BEARER}","X-Test-Client":"local",
                       "X-Api-Key":"${CC_DEMO_KEY}"}}}})
        self.go(verify=True)
        self.assertFalse(server.calls)
        with codex_cli.sandbox_profile() as (tmp, env):
            env.update(CC_DEMO_BEARER="fixture-value", CC_DEMO_KEY="second-value",
                       NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1")
            client = codex_cli.Codex(codex_cli.locate(),tmp,env)
            codex_cli.install(self.target, self.report, self.pkg, client=client)
            self.assertFalse(server.calls)
            with client.server() as rpc:
                state = rpc("mcpServerStatus/list", {})["data"]
                self.assertTrue(any(x["name"]=="ccweb" and "salut" in x["tools"] for x in state), server.calls)
                thread = rpc("thread/start",{"ephemeral":True, "cwd":str(tmp),
                                             "sandbox":"read-only"})["thread"]["id"]
                reply = rpc("mcpServer/tool/call",{"threadId":thread,"server":"ccweb",
                                                   "tool":"salut","arguments":{}})
                self.assertEqual(reply["content"][0]["text"], "Salut!")
            self.assertIn(("tools/call", True),server.calls)
        config = (self.plugin/".mcp.json").read_text(encoding="utf-8")
        self.assertNotIn("fixture-value", config)
        self.assertNotIn("second-value", config)
