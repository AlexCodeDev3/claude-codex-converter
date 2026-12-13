"""Archive, integration and local Codex discovery tests."""
import json
import os
import stat
import zipfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_converter import Fixture, SKILL, codex_cli, ConversionError, extract, read_json, remote_archive, safe_parts


class Inputs(Fixture):
    def test_explicit_marketplace_output_outside_plugins(self):
        source = self.file(".claude-plugin/marketplace.json",{"plugins":[{"name":"ex","source":"./example"}]})
        self.file("example/skills/text/SKILL.md",SKILL)
        self.out = self.src / "example" / "out"
        with self.assertRaises(ConversionError):
            self.go(source)
        self.assertFalse(self.out.exists())

    def test_skills_only_retains_policy_but_omits_external_tools(self):
        self.file("skills/text/SKILL.md",SKILL)
        control = self.file("skills/text/agents/openai.yaml",
                            "dependencies:\n  tools:\n    - type: mcp\n      value: remote\n"
                            "policy:\n  allow_implicit_invocation: false\n")
        self.go(skills_only=True)
        converted = (self.plugin / "skills/text/agents/openai.yaml").read_text(encoding="utf-8")
        self.assertIn("allow_implicit_invocation: false", converted)
        self.assertNotIn("dependencies", converted)
        self.assertIn("dependencies",control.read_text(encoding="utf-8"))

    def test_external_catalog_links_pinned_and_not_fetched(self):
        self.file("marketplace.json",{"plugins":[
            {"name":"demo","source":{"source":"git-subdir","url":"https://github.com/user/repo.git",
                                     "sha":"abc1234","path":"plugins/skill one"}},
            {"name":"bad","source":{"source":"url","url":"https://user:DEMO_PRIVATE@github.com/u/r"}},
            {"name":"command","source":{"source":"command","command":"do-not-run"}}]})
        with patch("sources.download",side_effect=AssertionError("unexpected nested request")):
            self.go()
        self.assertEqual(self.report.external,[{"name":"demo","url":"https://github.com/user/repo/tree/abc1234/plugins/skill%20one"}])
        self.assertNotIn("DEMO_PRIVATE",self.report.markdown())

    def test_catalog_url_keeps_optional_subdirectory_and_pin(self):
        from sources import catalog_url
        sha = "abc1234" * 5 + "12345"
        for source,url,subpath in [
                ({"source":"url","url":"https://github.com/acme/studio.git","sha":sha,"ref":"main",
                  "path":"./plugins/skill one"}, f"https://github.com/acme/studio/tree/{sha}/plugins/skill%20one","plugins/skill one"),
                ({"source":"github","repo":"acme/studio","path":"tools"}, "https://github.com/acme/studio/tree/HEAD/tools","tools"),
                ({"source":"git","url":"https://gitlab.com/group/acme/repo.git","ref":"release","path":"tools/monthly"},
                 "https://gitlab.com/group/acme/repo/-/tree/release/tools/monthly","tools/monthly")]:
            with self.subTest(source=source):
                self.assertEqual(catalog_url(source), url)
                self.assertEqual(remote_archive(url)[1], subpath)

    def test_bad_optional_catalog_subfolder_never_imports_repository_root(self):
        from sources import catalog_url
        spec = {"source":"url","url":"https://github.com/acme/studio.git"}
        for path in ["../other", "x/../../a", "/bad", r"C:\temp", None, [], {}, 0, ""]:
            self.assertEqual(catalog_url({**spec,"path":path}), "", path)
        self.assertEqual(catalog_url({**spec,"path":"./"}),"https://github.com/acme/studio")
        self.assertEqual(catalog_url({**spec,"source":"git-subdir","path":"."}), "")

    def test_multiple_bracket_arguments_and_unquoted_hint(self):
        self.file("commands/run.md","---\ndescription: Run steps.\nargument-hint: [system] [--source <path>]\n"
                  "arguments: system target_stack\n---\nApply $system and $target_stack.")
        self.go()
        self.assertEqual(self.report.count("error"),0)
        body=(self.plugin / "skills/run/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Apply {{argument_1}} and {{argument_2}}.",body)

    def test_bad_windows_paths(self):
        for name in ("../outside", "C:\\outside", "/absolute", "ok/../outside", "nul.txt", "foo:bar",
                     "name.", "con", "X/COM1", "some\\..\\user", "//server/file", "file "):
            with self.subTest(name=name), self.assertRaises(ConversionError):
                safe_parts(name)

    def test_archive_zip_slip_and_case_collisions(self):
        for files in ([("../escape.txt","NO")],[("SKILL.md",SKILL),("skill.md",SKILL)],[("C:/x","NO")]):
            with self.assertRaises(ConversionError):
                self.go(self.archive(files))
        self.assertFalse((self.root / "escape.txt").exists())

    def test_archive_symlinks(self):
        link=zipfile.ZipInfo("link")
        link.create_system=3
        link.external_attr=(stat.S_IFLNK | 0o777) << 16
        with self.assertRaises(ConversionError):
            self.go(self.archive([(link,"../elsewhere")]))

    def test_corrupt_and_oversize_zip(self):
        with self.assertRaises(ConversionError):
            self.go(self.file("empty.zip","not zip data"))
        with patch("sources.MAX_SINGLE",8),self.assertRaises(ConversionError):
            self.go(self.archive([("SKILL.md",SKILL)]))

    def test_wrapped_and_single_command_zip(self):
        self.go(self.archive([("demo-main/.claude-plugin/plugin.json",'{"name":"demo"}'),
                              ("demo-main/skills/text/SKILL.md",SKILL)]))
        self.assertEqual(self.pkg.name,"demo")
        self.go(self.archive([("hello.md","Salută utilizatorul.")]))
        self.assertEqual(self.pkg.commands,1)

    def test_public_urls(self):
        self.assertEqual(remote_archive("https://github.com/g/r.git"),("https://codeload.github.com/g/r/zip/HEAD","","r"))
        self.assertEqual(remote_archive("https://github.com/g/r/blob/main/a/b/SKILL.md")[1],"a/b")
        self.assertEqual(remote_archive("https://github.com/g/r/blob/main/.claude-plugin/marketplace.json")[1],"")
        addr, sub, repo = remote_archive("https://gitlab.com/group/sub/repo/-/tree/main/lang/tool")
        self.assertEqual((sub,repo),("lang/tool","repo"))
        self.assertIn("group%2Fsub%2Frepo",addr)
        for link in ("http://github.com/g/r", "https://github.com.invalid/g/r", "https://user:pw@github.com/g/r",
                     "https://example.invalid/g/r","https://github.com/g/r/tree/main/%2e%2e"):
            with self.assertRaises(ConversionError):
                remote_archive(link)

    def test_subtree_extract(self):
        path=self.archive([("repo-main/a/b/SKILL.md",SKILL),("repo-main/a/b/doc.md","doc"),
                           ("repo-main/a/c/SKILL.md",SKILL)])
        result=extract(path,self.root / "zip","a/b")
        self.assertEqual(result.name,"b")
        self.assertEqual(sorted(p.name for p in result.iterdir()),["SKILL.md","doc.md"])
        self.assertFalse((result.parent / "c").exists())

    def test_github_single_markdown_blob(self):
        archive=self.archive([("repo-main/agents/translate.md","Translate."),("repo-main/commands/run.md","Run.")])
        with patch("sources.download",side_effect=lambda address,dest:dest.write_bytes(archive.read_bytes())):
            self.go("https://github.com/user/repo/blob/main/agents/translate.md")
            self.assertEqual(self.pkg.agents,1)
            self.go("https://github.com/user/repo/blob/main/commands/run.md")
            self.assertEqual(self.pkg.commands,1)

    def test_style_markdown_links_retain_the_activation_policy(self):
        archive=self.archive([("repo-main/output-styles/short.md","Use short answers."),
                              ("repo-main/agents/extra.md","Other operation.")])
        for url in ("https://github.com/user/repo/blob/main/output-styles/short.md",
                    "https://raw.githubusercontent.com/user/repo/refs/heads/main/output-styles/short.md",
                    "https://gitlab.com/user/repo/-/raw/main/output-styles/short.md"):
            with self.subTest(url=url), patch("sources.download",side_effect=lambda address,dest:dest.write_bytes(archive.read_bytes())):
                self.go(url)
                self.assertEqual((self.pkg.styles,self.pkg.commands,self.pkg.agents),(1,0,0))
                policy=self.plugin/"skills"/self.pkg.skills[0]/"agents/openai.yaml"
                self.assertIn("allow_implicit_invocation: false",policy.read_text(encoding="utf-8"))

    def test_public_raw_links_and_github_zip(self):
        for url,branch in [
                ("https://raw.githubusercontent.com/o/p/refs/heads/main/skills/short/SKILL.md","refs/heads/main"),
                ("https://raw.githubusercontent.com/o/p/main/skills/short/SKILL.md?ignored=1","main"),
                ("https://github.com/o/p/raw/refs/tags/v1/skills/short/SKILL.md","refs/tags/v1")]:
            self.assertEqual(remote_archive(url),(f"https://codeload.github.com/o/p/zip/{branch}","skills/short","p"))
        for ref in ("main","refs/tags/v1.0","refs/heads/feature/test"):
            self.assertEqual(remote_archive(f"https://github.com/o/p/archive/{ref}.zip"),
                             ("https://codeload.github.com/o/p/zip/"+ref,"","p"))
        uri, path, project=remote_archive("https://gitlab.com/a/b/plugin/-/raw/main/skills/x/SKILL.md")
        self.assertIn("projects/a%2Fb%2Fplugin/",uri)
        self.assertEqual((path,project),("skills/x","plugin"))

    def test_direct_urls_reject_invalid_hosts_and_ambiguous_archives(self):
        for url in ("https://raw.githubusercontent.com.invalid/o/p/main/file.md",
                    "https://someone@raw.githubusercontent.com/o/p/main/file.md",
                    "https://raw.githubusercontent.com/o/p/main",
                    "https://github.com/o/p/archive/refs/heads/%2e%2e.zip",
                    "https://github.com/o/p/archive/refs/heads/.zip",
                    "https://github.com/o/p/raw/refs/heads",
                    "https://gitlab.com/a/b/-/raw/main",
                    "https://github.com/o/p/archive/main.tar.gz"):
            with self.subTest(url=url), self.assertRaises(ConversionError):
                remote_archive(url)

    def test_manifest_path_escape_omitted(self):
        self.file(".claude-plugin/plugin.json",{"name":"oops","skills":["../private"]})
        self.file("skills/text/SKILL.md",SKILL)
        self.go()
        self.assertEqual(len(self.report.active),0)
        self.assertTrue(self.report.count("error"))


class Integrations(Fixture):
    def test_docker_forwards_declared_environment_variable(self):
        self.file(".mcp.json",{"demo":{"command":"docker","args":["run","-i","--rm","-e","TEST_TOKEN=${TEST_TOKEN}","image"]}})
        self.go()
        server=read_json(self.plugin / ".mcp.json")["mcpServers"]["demo"]
        self.assertEqual(server["env_vars"],["TEST_TOKEN"])
        self.assertEqual(server["args"][-2],"TEST_TOKEN")
        self.assertEqual(self.pkg.required_env,["TEST_TOKEN"])

    def test_hook_and_mcp(self):
        self.mixed()
        self.go()
        self.assertEqual(self.pkg.hooks,["SessionStart","PreToolUse"])
        windows=read_json(self.plugin / "hooks/hooks.json")["hooks"]["SessionStart"][0]["hooks"][0]
        self.assertIn("$env:PLUGIN_ROOT",windows["commandWindows"])
        self.assertIn("${PLUGIN_ROOT}",windows["command"])
        cfg=read_json(self.plugin / ".mcp.json")["mcpServers"]
        self.assertEqual(sorted(cfg),["local","online"])
        self.assertEqual(cfg["online"]["bearer_token_env_var"],"MY_TOKEN")
        self.assertEqual(cfg["online"]["env_http_headers"]["X-Api-Key"],"ONLINE_X_API_KEY")
        self.assertEqual(cfg["online"]["http_headers"]["X-Client"],"test")
        self.assertEqual(cfg["local"]["args"],["./scripts/ping.py"])
        self.assertEqual(cfg["local"]["env_vars"],["TOKEN"])
        self.assertFalse(any("DEMO_PRIVATE" in p.read_text(encoding="utf-8") for p in self.target.rglob("*") if p.is_file()))
        self.assertTrue(self.report.count("manual"))
        self.assertFalse(self.sentinel.exists())

    def test_skills_only_explicitly_removes_config_files(self):
        self.mixed()
        self.go(skills_only=True)
        self.assertEqual(self.pkg.skills,["text"])
        self.assertEqual(self.pkg.hooks+self.pkg.servers,[])
        manifest=read_json(self.plugin / ".codex-plugin/plugin.json")
        for key in ("mcpServers","hooks"):
            self.assertNotIn(key,manifest)
        self.assertFalse((self.plugin / "hooks/hooks.json").exists())
        self.assertFalse((self.plugin / ".mcp.json").exists())

    def test_remove_custom_mcp_file_in_skill(self):
        self.file(".claude-plugin/plugin.json",{"name":"test","mcpServers":"skills/a/settings/private.json"})
        self.file("skills/a/SKILL.md",SKILL)
        self.file("skills/a/settings/private.json",{"my_tool":{"command":"test","env":{"API_KEY":"DONT_COPY_ME"}}})
        for opt in (True,False):
            self.go(skills_only=opt)
            self.assertFalse(any("DONT_COPY_ME" in p.read_text(encoding="utf-8") for p in self.target.rglob("*") if p.is_file()))

    def test_missing_and_invalid_components_are_reported(self):
        self.file(".claude-plugin/plugin.json",{"name":"test","mcpServers":"absent.json","lspServers":{},
                                                "hooks":"bad.json","userConfig":{}})
        self.file("skills/a/SKILL.md",SKILL)
        self.file("bad.json","{bad json")
        self.go()
        self.assertEqual(self.pkg.skills,["text"])
        self.assertGreaterEqual(self.report.count("manual"),4)

    def test_unsupported_hook_condition_not_dropped(self):
        self.file("hooks/hooks.json",{"hooks":{"PreToolUse":[
            {"unknownFilter":"must match","hooks":[{"type":"command","command":"echo skip"}]}]}})
        self.file("commands/one.md","Do it.")
        self.go()
        self.assertFalse(self.pkg.hooks)
        self.assertTrue(self.report.count("manual"))

    def test_install_bound_to_verified_content(self):
        self.file("SKILL.md",SKILL)
        self.go()
        self.pkg.verification="ok"
        (self.plugin / "skills/text/SKILL.md").write_text("changed",encoding="utf-8")
        with self.assertRaisesRegex(ConversionError,"schimbat"):
            codex_cli.install(self.target,self.report,self.pkg,client=object())

    def test_codex_comparison_rejects_missing_skill(self):
        self.file("SKILL.md",SKILL)
        self.go()
        with self.assertRaises(ConversionError):
            codex_cli.check_package(lambda *args:{"plugin":{"skills":[]}}, self.target / "index",self.pkg)


@unittest.skipUnless(codex_cli.locate() and os.environ.get("TEST_CODEX")=="1",
                     "Set TEST_CODEX=1 to run the real CLI against a disposable CODEX_HOME")
class CodexChecks(Fixture):
    def test_cli_mixed_detection_without_running_commands(self):
        self.mixed()
        self.go(verify=True)
        self.assertEqual(self.pkg.verification,"ok",self.report.markdown())
        self.assertEqual(len(self.pkg.detected["mcp"]),2)
        self.assertEqual(len(self.pkg.detected["hooks"]),2)
        self.assertFalse(self.sentinel.exists())

    def test_isolated_install_and_duplicate_refusal(self):
        before = os.environ.get("CODEX_HOME")
        self.file(".claude-plugin/plugin.json",{"name":"example"})
        self.file("skills/text/SKILL.md",SKILL)
        self.go(verify=True)
        self.assertTrue(self.report.clean(),self.report.markdown())
        with codex_cli.sandbox_profile() as (tmp,env):
            self.assertEqual(Path(env["CODEX_HOME"]).parent,tmp)
            cli=codex_cli.Codex(codex_cli.locate(),tmp,env)
            name=codex_cli.install(self.target,self.report,self.pkg,client=cli)
            self.assertEqual(name,"example@"+self.report.catalog)
            with self.assertRaisesRegex(ConversionError,"deja"):
                codex_cli.install(self.target,self.report,self.pkg,client=cli)
            with cli.server() as rpc:
                resp=rpc("skills/list",{"cwds":[str(tmp)],"forceReload":True})["data"][0]
                self.assertIn("example:text",{entry["name"] for entry in resp["skills"] if entry["enabled"]})
                self.assertFalse(resp["errors"])
        self.assertEqual(before,os.environ.get("CODEX_HOME"))
