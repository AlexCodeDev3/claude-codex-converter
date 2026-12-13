"""Integration check with a local, self-contained MCP server. No external service or model."""
import os
import unittest

from test_converter import Fixture, codex_cli

SERVER = r"""import json,sys,os
from pathlib import Path
def log(msg):
    with open(log_file,"a",encoding="utf-8") as file:
        file.write(msg + "\n")
log("cwd="+str(Path.cwd())+";script="+str(Path(__file__)))
for line in sys.stdin:
    obj=json.loads(line)
    method=obj.get("method","")
    log(method)
    if "id" not in obj: continue
    result={}
    if method=="initialize":
        result={"protocolVersion":obj["params"]["protocolVersion"],"serverInfo":{"name":"ccdemo","version":"1.0.0"},"capabilities":{"tools":{}}}
    if method=="tools/list":
        result={"tools":[{"name":"salut","description":"Return the greeting","inputSchema":{"type":"object","properties":{}}}]}
    if method=="resources/list":result={"resources":[]}
    if method=="resources/templates/list":result={"resourceTemplates":[]}
    if method=="prompts/list":result={"prompts":[]}
    if method=="tools/call":result={"content":[{"type":"text","text":"Buna ziua!"}]}
    print(json.dumps({"jsonrpc":"2.0","id":obj["id"],"result":result}),flush=True)
"""


@unittest.skipUnless(os.environ.get("TEST_CODEX") == "1" and codex_cli.locate(),
                     "Pentru testul de integrare setează TEST_CODEX=1 și instalează Codex CLI.")
class Runtime(Fixture):
    def test_local_mcp_tool_runs_only_when_requested(self):
        self.file(".claude-plugin/plugin.json", {"name":"demo","description":"Test local MCP"})
        self.file("scripts/hello.py", "log_file=" + repr(str(self.sentinel)) + "\n" + SERVER)
        self.file(".mcp.json", {"mcpServers":{"ccdemo":{
            "command":"python", "args":["${CLAUDE_PLUGIN_ROOT}/scripts/hello.py"]}}})
        self.go(verify=True)
        self.assertFalse(self.sentinel.exists())
        with codex_cli.sandbox_profile() as (tmp, env):
            client = codex_cli.Codex(codex_cli.locate(), tmp, env)
            codex_cli.install(self.target, self.report, self.pkg, client=client)
            self.assertFalse(self.sentinel.exists())
            with client.server() as rpc:
                status = rpc("mcpServerStatus/list", {})
                self.assertTrue(any("salut" in x["tools"] for x in status["data"]))
                thread = rpc("thread/start", {"ephemeral":True, "cwd":str(tmp),
                                              "sandbox":"read-only"})["thread"]["id"]
                reply = rpc("mcpServer/tool/call", {"threadId":thread, "server":"ccdemo",
                                                    "tool":"salut", "arguments":{}})
                self.assertEqual(reply["content"][0]["text"], "Buna ziua!")
            log = self.sentinel.read_text(encoding="utf-8")
            self.assertIn("tools/call", log)
            self.assertIn(env["CODEX_HOME"].casefold(), log.casefold())
