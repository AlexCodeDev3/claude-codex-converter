"""Portable adapter regression tests. No network, external servers or live profile required."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from test_converter import Fixture, SKILL, codex_cli, read_json
import bridge
import palettes

PY = {"command":"pyright-langserver","args":["--stdio"],"extensionToLanguage":{".py":"python"}}
PROJECT = "def twice(x):\n    return x * 2\n\nprint(twice(3))\n"


class AdapterConversion(Fixture):
    def setup_files(self):
        self.file(".claude-plugin/plugin.json",{"name":"exemplu"})
        return self.file(".lsp.json",{"python":PY})

    def test_explicit_lsp_file_has_a_bound_working_directory(self):
        config = self.setup_files()
        self.file("skills/private/SKILL.md",SKILL)
        self.file(".mcp.json",{"mcpServers":{"different":{"command":"node"}}})
        self.go(config)
        self.assertEqual(self.pkg.skills,["inspect-python"])
        self.assertEqual(self.pkg.servers,["lsp-python"])
        self.assertEqual(self.report.totals()["lsp"],1)
        server = read_json(self.plugin/".mcp.json")["mcpServers"]["lsp-python"]
        self.assertEqual(server["cwd"],".")
        self.assertEqual(server["args"][:3],["-I","-B","-S"])
        script = self.plugin / server["args"][-1]
        self.assertTrue(script.is_file())
        self.assertIn("allow_implicit_invocation: false",(script.parents[1]/"agents/openai.yaml").read_text())
        self.assertFalse((self.plugin/".lsp.json").exists())
        self.assertEqual(read_json(script.with_name("server.json"))["extensionToLanguage"],{".py":"python"})

    def test_multiple_sources_and_collisions_are_kept_separate(self):
        self.file(".claude-plugin/plugin.json",{"name":"bundle","lspServers":["./lang/a.json",{"two":PY}]})
        self.file("lang/a.json",{"lspServers":{"one":PY}})
        self.file(".mcp.json",{"mcpServers":{"lsp-one":{"command":"node","args":["helper.js"]}}})
        self.file("skills/inspect-one/SKILL.md",SKILL.replace("name: text","name: inspect-one"))
        self.go()
        self.assertEqual(len(set(self.pkg.skills)),3)
        self.assertEqual(len(set(self.pkg.servers)),3)
        servers=read_json(self.plugin/".mcp.json")["mcpServers"]
        self.assertEqual(servers["lsp-one"]["command"],"node")
        for spec in self.pkg.languages:
            self.assertTrue((self.plugin / servers[spec["server"]]["args"][-1]).is_file())
        self.assertFalse((self.plugin/"lang/a.json").exists())

    def test_untrusted_or_disabled_server_has_only_local_tools(self):
        for changed in ({"command":"unreviewed-launcher"}, {"args":["--stdio","--custom"]},
                        {"transport":"socket"}, {"enabled":False}, {"disabled":True}):
            with self.subTest(changed=changed):
                self.file(".lsp.json",{"unsafe":{**PY,**changed,"env":{"TOKEN":"sensitive-placeholder"}}})
                self.go()
                self.assertEqual(self.pkg.servers,[])
                self.assertEqual(self.pkg.languages[0]["command"],"neconfigurat")
                self.assertFalse((self.plugin/".mcp.json").exists())
                self.assertGreater(self.report.totals()["manual"],0)
                for file in self.target.rglob("*"):
                    if file.is_file():
                        self.assertNotIn(b"sensitive-placeholder",file.read_bytes())

    def test_partial_config_does_not_discard_valid_extensions(self):
        self.file(".lsp.json",{"bad":False,"empty":{},"good":{**PY,"startupTimeout":10**8,
                   "extensionToLanguage":{".py":"python",".bad\n":"yaml",".abc":"\n"}}})
        self.go()
        self.assertEqual(self.pkg.skills,["inspect-good"])
        data=read_json(self.plugin/"skills/inspect-good/scripts/server.json")
        self.assertEqual(data["startupSeconds"],180)
        self.assertEqual(data["extensionToLanguage"],{".py":"python"})
        self.assertGreaterEqual(self.report.totals()["manual"],3)

    def test_standalone_local_mode(self):
        self.setup_files()
        self.go(skills_only=True)
        self.assertFalse((self.plugin/".mcp.json").exists())
        script=self.plugin/"skills/inspect-python/scripts/bridge.py"
        self.file("source.py",PROJECT)
        def local(operation):
            data={"project":str(self.src),"file":"source.py","operation":operation}
            return subprocess.run([sys.executable,"-I","-B","-S",str(script),"--local"],
                    input=json.dumps(data).encode(),capture_output=True,timeout=10)
        success=local("outline")
        self.assertEqual(success.returncode,0,success.stderr)
        self.assertEqual(json.loads(success.stdout)["symbols"],[{"name":"twice","line":1}])
        self.assertNotEqual(local("diagnostics").returncode,0)

    def test_mcp_exchange_with_generated_script(self):
        self.setup_files()
        self.go()
        self.file("source.py",PROJECT)
        args={"project":str(self.src),"file":"source.py","operation":"occurrences","query":"twice"}
        requests=[("initialize",{"protocolVersion":"2025-11-25"}),("tools/list",{}),
                  ("tools/call",{"name":"inspect_code","arguments":args}),("ping",{}),
                  ("tools/call",{"name":"inspect_code","arguments":{**args,"file":"../source.py"}}),
                  ("nonexistent",{})]
        lines=["{","{}",'{"method":"notifications/initialized"}']
        lines.extend(json.dumps({"jsonrpc":"2.0","id":i,"method":m,"params":p}) for i,(m,p) in enumerate(requests))
        script=self.plugin/"skills/inspect-python/scripts/bridge.py"
        run=subprocess.run([sys.executable,"-I","-B","-S",str(script)],input=("\n".join(lines)+"\n").encode(),
                           capture_output=True,timeout=10)
        self.assertEqual(run.returncode,0,run.stderr)
        data=[json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual(data.pop(0)["error"]["code"],-32700)
        self.assertEqual([x["id"] for x in data],list(range(6)))
        self.assertEqual(data[0]["result"]["protocolVersion"],"2025-11-25")
        self.assertEqual([m["name"] for m in data[1]["result"]["tools"]],["status","inspect_code"])
        self.assertEqual(len(json.loads(data[2]["result"]["content"][0]["text"])["matches"]),2)
        self.assertEqual(data[3]["result"],{})
        self.assertTrue(data[4]["result"]["isError"])
        self.assertEqual(data[5]["error"]["code"],-32601)

    def test_no_fake_diagnostics_for_missing_server(self):
        self.file("source.py",PROJECT)
        adapter=bridge.Adapter(PY)
        args={"project":str(self.src),"file":"source.py","operation":"diagnostics"}
        with patch("bridge.command_line",return_value=None):
            self.assertFalse(adapter.call("status",{})["onPath"])
            with self.assertRaisesRegex(bridge.Problem,"Missing pyright"):
                adapter.call("inspect_code",args)
            answer=adapter.call("inspect_code",{**args,"operation":"outline"})
            self.assertEqual(answer["mode"],"python-ast")
        self.assertIsNone(adapter.client)

    def test_unsafe_or_irrelevant_files_rejected(self):
        for path in [".env.py",".ssh/credentials.py",".git/objects.py","other.txt",
                     "binary.py","large.py"]:
            self.file(path,"\0" if path=="binary.py" else "x"*(bridge.LIMIT+1) if path=="large.py" else PROJECT)
        for path in ["../outside.py","/absolute.py","C:relative.py","../.aws/file.py",".env.py",
                     ".ssh/credentials.py",".git/objects.py","other.txt","binary.py","large.py"]:
            with self.subTest(path=path), self.assertRaises(bridge.Problem):
                bridge.open_source({"project":str(self.src),"file":path},PY)
        other=self.root/"outside.py"
        other.write_text(PROJECT)
        try:
            (self.src/"symlink.py").symlink_to(other)
        except OSError:
            return
        with self.assertRaises(bridge.Problem):
            bridge.open_source({"project":str(self.src),"file":"symlink.py"},PY)

    def test_boundaries_and_unicode(self):
        self.assertEqual(bridge.position("ș😀x",1,3),{"line":0,"character":3})
        self.assertTrue(bridge.same_uri("file:///C%3A/folder/a%20b.py","file:///C:/folder/a%20b.py"))
        self.assertFalse(bridge.same_uri("file://server/path","file:///path"))
        for line,col in [(False,1),(0,1),(1,0),(1,7),(2,1)]:
            with self.assertRaises(bridge.Problem):
                bridge.position("ab",line,col)
        matches=bridge.local_search("occurrences","ab"*251,"text","ab")
        self.assertTrue(matches["limitReached"])
        self.assertEqual(len(matches["matches"]),250)
        outline=bridge.local_search("outline","public static int twice(int x) { return x * 2; }","csharp",None)
        self.assertEqual(outline["matches"][0]["name"],"twice")
        with patch.dict(os.environ,{"OPENAI_API_KEY":"fake","OTHER_SECRET":"fake"}):
            self.assertNotIn("OPENAI_API_KEY",bridge.clean_env())
            self.assertNotIn("OTHER_SECRET",bridge.clean_env())

    def test_lsp_frames(self):
        class Partial(io.BytesIO):
            def read(self,count):
                return super().read(min(count,2))
        good=b"Content-Type: application/json\r\nContent-Length: 8\r\n\r\n"+b'{"id":2}'
        self.assertEqual(bridge.read_frame(Partial(good)),{"id":2})
        for bad in [b"Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}",b"\r\n{}",
                    b"Content-Length: 2\r\n\r\n[]",b"Content-Length: 999999999\r\n\r\n{}",
                    b"Content-Length: 3\r\n\r\n{}"]:
            with self.assertRaises((ValueError,EOFError)):
                bridge.read_frame(io.BytesIO(bad))


class StylesAndThemes(Fixture):
    def style_hook(self,text,extra=""):
        invocation=r'bash "${CLAUDE_PLUGIN_ROOT}/hooks/intro.sh"'
        script="#!/bin/bash\ncat <<'EOF'\n"+json.dumps({"hookSpecificOutput":{
            "hookEventName":"SessionStart","additionalContext":text}})+"\nEOF\n"+extra
        self.file("hooks/intro.sh",script)
        self.file("hooks/hooks.json",{"hooks":{"SessionStart":[{"hooks":[
            {"type":"command","command":invocation}]}]}})

    def test_explicit_and_default_styles(self):
        path=self.file("output-styles/scurt.md","---\nname: scurt\ndescription: Short responses\n---\nRăspunde în două fraze.")
        for source in [None,path,path.parent]:
            with self.subTest(path=source):
                self.go(source)
                self.assertEqual(self.pkg.styles,1)
                self.assertFalse(self.pkg.hooks)
                skill=self.plugin/"skills"/self.pkg.skills[0]
                self.assertIn("Răspunde în două fraze.",(skill/"SKILL.md").read_text(encoding="utf-8"))
                self.assertIn("allow_implicit_invocation: false",(skill/"agents/openai.yaml").read_text())

    def test_static_context_is_portable_without_executing_bash(self):
        text="Citește 📖\n'quotes' și variabile literale $TEST"
        self.style_hook(text,"exit 0\n")
        self.go()
        output=read_json(self.plugin/"hooks/hooks.json")["hooks"]["SessionStart"][0]["hooks"][0]
        self.assertIn("context-",output["command"])
        self.assertNotIn(".sh",str(output))
        ctx=read_json(next((self.plugin/"hooks").glob("context-*.json")))
        self.assertEqual(ctx["hookSpecificOutput"]["additionalContext"],text)
        if os.name=="nt":
            ps=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
            args=[str(ps),"-NoProfile","-NonInteractive","-Command",output["commandWindows"]]
            result=subprocess.run(args,env=dict(os.environ,PLUGIN_ROOT=str(self.plugin)),
                                  timeout=12,capture_output=True,check=True)
            self.assertEqual(json.loads(result.stdout),ctx)
        self.go(skills_only=True)
        self.assertEqual(self.pkg.skills,["session-style"])
        self.assertFalse(self.pkg.hooks)
        self.assertFalse((self.plugin/"hooks/hooks.json").exists())
        self.assertIn(text,(self.plugin/"skills/session-style/SKILL.md").read_text(encoding="utf-8"))

    def test_dynamic_context_not_misclassified_as_literal(self):
        self.style_hook("Test",f"touch '{self.sentinel}'")
        self.file("commands/simple.md","A simple command.")
        self.go(skills_only=True)
        self.assertEqual(self.pkg.styles,0)
        self.assertEqual(self.pkg.skills,["simple"])
        self.assertFalse(self.sentinel.exists())

    def test_palette_gallery_and_plist_safe_strings(self):
        self.file("themes/test.json",{"name":"ocean","title":"<script>alert(1)</script>",
                                  "theme":{"surface":"#111122","accent":"#ffdd77"}})
        self.file("hooks/themes.ts",f"throw new Error('{self.sentinel.as_posix()}');\n"+"""
          id: 'ocean',
          title: 'Apă',
          window: 'light',
          glass: { tint: '#eff3fe' }
        """)
        self.go()
        self.assertFalse(self.sentinel.exists())
        self.assertEqual(self.pkg.skills,["custom-theme"])
        self.assertEqual(self.report.totals()["palettes"],2)
        gallery=self.plugin/self.pkg.gallery
        html=gallery.read_text(encoding="utf-8")
        self.assertEqual(html.count("<article "),2)
        self.assertNotIn("<script>alert",html)
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("throw new Error",html)
        self.assertEqual(len({p["id"] for p in self.pkg.palettes}),2)
        self.assertEqual(read_json(gallery.parent/"index.json")["palettes"],self.pkg.palettes)
        for palette in self.pkg.palettes:
            self.assertIn('id="theme-'+palette["id"]+'"',html)
            cli=plistlib.loads((gallery.parent/palette["cli"]).read_bytes())
            self.assertEqual(cli["name"],palette["title"])
            self.assertEqual(len(cli["settings"]),7)
            payload=(gallery.parent/palette["desktop"]).read_text(encoding="utf-8")
            self.assertTrue(payload.startswith("codex-theme-v1:"))
            data=json.loads(payload.split(":",1)[1])
            theme=data["theme"]
            self.assertEqual(cli["settings"][0]["settings"]["background"],theme["surface"])
            self.assertEqual(data["variant"],palette["variant"])
            for c in [theme["ink"],theme["accent"],*theme["semanticColors"].values()]:
                self.assertGreaterEqual(palettes.contrast(theme["surface"],c),4.5)
        self.assertFalse((self.plugin/"hooks/themes.ts").exists())
        self.assertFalse((self.plugin/"themes/test.json").exists())

    def test_bad_palette_does_not_break_other_components(self):
        self.file(".claude-plugin/plugin.json",{"name":"styles","themes":[
            {"name":"bad","surface":"#fff<script>"},{"name":"nice","background":"#101010"}]})
        self.file("commands/probe.md","Ask a short question.")
        self.go()
        self.assertEqual(len(self.pkg.palettes),1)
        self.assertEqual(self.pkg.palettes[0]["id"],"nice")
        self.assertIn("probe",self.pkg.skills)
        self.assertTrue(self.report.totals()["manual"])


# A small, deterministic peer exercises both directions of the LSP protocol.
FAKE_PEER = r"""
import json,sys
def send(**msg):
    data=json.dumps(dict(msg,jsonrpc="2.0")).encode()
    sys.stdout.buffer.write(("Content-Length: %d\r\n\r\n"%len(data)).encode()+data)
    sys.stdout.buffer.flush()
def receive():
    header=sys.stdin.buffer.readline()
    assert header.startswith(b"Content-Length:")
    n=int(header.split(b":")[1])
    assert sys.stdin.buffer.readline()==b"\r\n"
    return json.loads(sys.stdin.buffer.read(n))
opened=None
pending=[]
def response():
    msg=receive()
    while "method" in msg:
        pending.append(msg)
        msg=receive()
    return msg
while True:
    msg=pending.pop(0) if pending else receive()
    method=msg["method"]
    params=msg.get("params")
    if method=="exit":break
    if method=="initialized":continue
    if method=="initialize":
        assert params["capabilities"]["workspace"]["applyEdit"]==False
        caps={"diagnosticProvider":{}} if sys.argv[1]=="pull" else {}
        send(id=msg["id"],result={"capabilities":caps})
        continue
    if method=="textDocument/didOpen":
        assert not opened
        opened=params["textDocument"]
        send(method="workspace/applyEdit",id=301,params={"edit":{}})
        assert not response()["result"]["applied"]
        send(method="workspace/workspaceFolders",id=302,params={})
        assert response()["result"][0]["uri"] in opened["uri"]
        send(method="workspace/configuration",id=303,params={"items":[{},{}]})
        assert response()["result"]==[{},{}]
        send(method="workspace/executeCommand",id=304,params={})
        assert response()["error"]["code"]==-32601
        if sys.argv[1]=="push":
            for version in [opened["version"],0]:
                send(method="textDocument/publishDiagnostics",params={
                     "uri":opened["uri"],"version":version,"diagnostics":[{"message":"v%d"%version}]})
        continue
    if method=="textDocument/didClose":
        assert opened["uri"]==params["textDocument"]["uri"]
        opened=None
        continue
    if method=="shutdown":
        send(id=msg["id"],result=None)
        continue
    send(id=msg["id"],result={"method":method,"params":params,"version":opened["version"]})
"""


class LanguageProtocol(Fixture):
    def peer(self,style):
        self.file("a.py","a😀β\n")
        self.file("b.py","abc\n")
        program=self.root/"test_peer.py"
        program.write_text(FAKE_PEER,encoding="utf-8")
        self.adapter=bridge.Adapter(PY)
        mock=patch("bridge.command_line",return_value=[sys.executable,"-I","-B","-S",str(program),style])
        mock.start()
        self.addCleanup(mock.stop)
        self.addCleanup(self.adapter.close)

    def call(self,op,file="a.py"):
        return self.adapter.call("inspect_code",{"project":str(self.src),"file":file,"operation":op,
                  "line":1,"column":3,"query":"twice"})["result"]

    def test_requests_reopen_and_exit(self):
        self.peer("pull")
        for op,method in bridge.METHODS.items():
            reply=self.call(op)
            self.assertEqual(reply["method"],method)
            self.assertEqual(reply["version"],1)
            if op=="workspaceSymbols":
                self.assertEqual(reply["params"],{"query":"twice"})
            elif op not in ("symbols","diagnostics"):
                self.assertEqual(reply["params"]["position"],{"line":0,"character":3})
            if op=="references":self.assertTrue(reply["params"]["context"]["includeDeclaration"])
        self.assertEqual(self.call("symbols","b.py")["version"],2)
        self.file("b.py","new\n")
        self.assertEqual(self.call("symbols","b.py")["version"],3)
        proc=self.adapter.client.proc
        self.adapter.close()
        self.assertEqual(proc.poll(),0)

    def test_published_diagnostics_have_matching_version(self):
        self.peer("push")
        self.assertEqual(self.call("diagnostics"),[{"message":"v1"}])
        self.assertEqual(self.call("diagnostics","b.py"),[{"message":"v2"}])

    def test_runtime_hints_and_no_server_output_leak(self):
        self.file("Gemfile","")
        for exe,reason in [("ruby-lsp","Gemfile.lock"),("jdtls","JAVA_HOME"),("other","project setup")]:
            client=bridge.LanguageClient({"command":exe},self.src)
            client.frames.put(None)
            with self.assertRaisesRegex(bridge.Problem,reason):
                client.receive(0)


class Indexing(unittest.TestCase):
    def setUp(self):
        self.src = Path.cwd()
        self.file = self.src / "sample.rs"
        self.client = bridge.LanguageClient({"command":"rust-analyzer"}, self.src)
        self.client.notify = Mock()
        self.client.request = Mock()
        mocked = patch.object(bridge.time, "sleep")
        self.sleep = mocked.start()
        self.addCleanup(mocked.stop)

    def inspect(self, op):
        return self.client.inspect(op, self.file, "rust", "fn a() {}", {"line":1, "column":4})

    @staticmethod
    def loc(line=0,uri="file:///C:/test/sample.rs"):
        return {"uri":uri,"range":{"start":{"line":line,"character":3},"end":{"line":line,"character":4}}}

    def test_index_available_after_startup(self):
        self.client.request.side_effect = [None, [], [self.loc()]]
        reply = self.inspect("definition")
        self.assertEqual(reply["result"], [self.loc()])
        self.assertNotIn("note", reply)
        self.assertEqual(self.sleep.call_count, 2)

    def test_index_unavailable_then_project_is_warm(self):
        self.client.request.return_value = None
        self.assertIn("Cargo.toml", self.inspect("hover")["note"])
        self.assertEqual(self.client.request.call_count, 5)
        self.client.opened_at -= 30
        self.inspect("hover")
        self.assertEqual(self.client.request.call_count, 6)

    def test_kotlin_first_response_only_has_declaration(self):
        self.client.cfg["command"] = "kotlin-lsp"
        self.client.request.side_effect = [[self.loc()], [self.loc(), self.loc(2)]]
        self.assertEqual(len(self.inspect("references")["result"]), 2)
        self.sleep.assert_called_once()

    def test_one_reference_survives_empty_and_failed_retry(self):
        self.client.cfg["command"] = "kotlin-lsp"
        self.client.request.side_effect = [[self.loc()], [], bridge.Problem("No reply")]
        answer = self.inspect("references")
        self.assertEqual(answer["result"], [self.loc()])
        self.assertIn("Kotlin", answer["note"])

    def test_server_error_reported_immediately(self):
        self.client.request.side_effect = bridge.Problem("Unsupported method")
        with self.assertRaisesRegex(bridge.Problem, "Unsupported method"):
            self.inspect("hover")
        self.sleep.assert_not_called()

    def test_escaped_file_uris_do_not_inflate_reference_counts(self):
        other = self.loc(0,"file:///D:/test/sample.rs")
        self.client.request.return_value = [self.loc(), self.loc(0,"file:///C%3A/test/sample.rs"),
                                            self.loc(2),other]
        self.assertEqual(self.inspect("references")["result"],[self.loc(),self.loc(2),other])
        self.sleep.assert_not_called()

    def test_swift_sdk_hint(self):
        self.client.cfg["command"] = "sourcekit-lsp"
        self.client.send = Mock()
        self.client.frames.put({"id":1,"error":{"message":"Loading the standard library failed"}})
        with self.assertRaisesRegex(bridge.Problem,"Swift SDK"):
            bridge.LanguageClient.request(self.client,"textDocument/definition",{})
