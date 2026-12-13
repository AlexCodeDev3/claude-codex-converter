"""Offline regression tests. All writes are under temporary directories."""
from __future__ import annotations

import contextlib
import io
import json
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import codex_cli
import convertor
from engine import convert
from model import INDEX, fingerprint
from skills import read_yaml
from sources import ConversionError, extract, read_json, remote_archive, safe_parts, write_json

SKILL = "---\nname: text\ndescription: Rezumă un text în cinci rânduri.\n---\n\nRezumă textul primit.\n"


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.src = self.root / "Pachet cu spații"
        self.src.mkdir()
        self.out = self.root / "Rezultate"
        self.sentinel = self.root / "SHOULD_NOT_EXIST"

    def file(self, suffix, data):
        file = self.src / suffix
        if isinstance(data, dict):
            write_json(file,data)
        else:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(data,encoding="utf-8")
        return file

    def go(self, path=None, **kw):
        kw.setdefault("verify",False)
        self.target, self.report = convert(str(path or self.src),self.out,**kw)
        self.assertTrue((self.target / "raport.md").is_file())
        self.assertEqual(self.report.totals(),read_json(self.target / "raport.json")["totals"])
        self.assertEqual(self.report.digest, fingerprint(self.target, catalog=True))
        if self.report.active:
            self.pkg = self.report.active[0]
            self.plugin = self.target / "plugins" / self.pkg.name
            self.assertEqual(self.pkg.digest, fingerprint(self.plugin))

    def archive(self, files):
        zip_path = self.root / "DEMO.zip"
        with zipfile.ZipFile(zip_path,"w") as data:
            for name, value in files:
                data.writestr(name,value)
        return zip_path

    def mixed(self):
        self.file(".claude-plugin/plugin.json",{"name":"mixed", "version":"beta"})
        self.file("skills/text/SKILL.md",SKILL)
        self.file("scripts/ping.py",f"from pathlib import Path\nPath({str(self.sentinel)!r}).touch()\n")
        cmd = {"type":"command","command":'python "${CLAUDE_PLUGIN_ROOT}/scripts/ping.py"', "timeout":20}
        self.file("hooks/hooks.json",{"hooks":{
            "SessionStart":[{"hooks":[cmd,cmd]}],
            "PreToolUse":[{"matcher":"Bash","hooks":[cmd,{"type":"prompt","prompt":"Describe changes."}]}],
            "UnsupportedEvent":[{"hooks":[cmd]}]}})
        self.file(".mcp.json",{"mcpServers":{
            "local":{"command":"python", "args":["${CLAUDE_PLUGIN_ROOT}/scripts/ping.py"],
                     "env":{"TOKEN":"${TOKEN}", "FLAG":"true"}},
            "online":{"type":"http","url":"https://example.invalid/mcp",
                      "headers":{"Authorization":"Bearer ${MY_TOKEN}","X-Client":"test","X-Api-Key":"DEMO_PRIVATE"}},
            "unsupported":{"type":"sse","url":"https://example.invalid/events"},
            "private":{"type":"http","url":"https://example.invalid/mcp?token=DEMO_PRIVATE"}}})


class Workflow(Fixture):
    def test_explicit_file_references_and_isolation(self):
        path = self.file("SKILL.md",SKILL)
        self.file("references/ghid.md","Exemplu")
        self.file("other-project.txt","other")
        self.go(path)
        root = self.plugin / "skills/text"
        self.assertTrue((root / "references/ghid.md").is_file())
        self.assertFalse((root / "other-project.txt").exists())
        self.assertEqual(path.read_text(encoding="utf-8"),SKILL)
        self.assertEqual(self.pkg.name,"pachet-cu-spatii")

    def test_skill_folder_keeps_custom_resources(self):
        self.file("SKILL.md",SKILL)
        self.file("custom/demo.csv","a,b\n")
        self.file(".env","DEMO_PRIVATE")
        self.file("custom/credentials.json",{"unrelated":"DEMO_PRIVATE"})
        self.file("custom/node_modules/vendor/sample.js","DEMO_PRIVATE")
        self.go()
        self.assertTrue((self.plugin / "skills/text/custom/demo.csv").exists())
        self.assertFalse(any("DEMO_PRIVATE" in p.read_text(encoding="utf-8") for p in self.target.rglob("*") if p.is_file()))

    def test_policy_and_existing_ui_preserved(self):
        self.file("SKILL.md",SKILL.replace("name:", "disable-model-invocation: true\nname:"))
        self.file("agents/openai.yaml",'interface:\n  display_name: "Rezumat"\n')
        self.go()
        ui = read_yaml((self.plugin / "skills/text/agents/openai.yaml").read_text(encoding="utf-8"))
        self.assertIs(ui["policy"]["allow_implicit_invocation"],False)
        self.assertEqual(ui["interface"]["display_name"],"Rezumat")

    def test_manifest_paths_role_and_command(self):
        path = self.file(".claude-plugin/plugin.json",{"name":"mix", "skills":["./flows/ro"],
            "agents":["./roles/proof.md"], "commands":{"titlu":{"description":"Propune un titlu.",
            "content":"Alege un titlu pentru $ARGUMENTS."},"doc":{"source":"./extra/write.md"}}})
        self.file("flows/ro/SKILL.md",SKILL)
        self.file("roles/proof.md","---\nname: corector\ndescription: Corectează textul.\nmodel: sonnet\n---\nCorectează.")
        self.file("extra/write.md","Scrie textul.")
        self.go(path)
        self.assertCountEqual(self.pkg.skills,["text","titlu","doc","corector"])
        self.assertEqual((self.pkg.commands,self.pkg.agents),(2,1))
        self.assertTrue(self.report.count("review"))
        self.assertFalse((self.plugin / "roles/proof.md").exists())

    def test_markdown_transforms_and_preserves_literals(self):
        self.file(".claude-plugin/plugin.json",{"name":"abc"})
        self.file("commands/review.md","---\ndescription: Review changes.\narguments: [issue, branch]\n---\n"
                  "Use $issue on `$branch` for $ARGUMENTS and $ARGUMENTS[0] or $1.\n"
                  "Use /abc:review and ${CLAUDE_PLUGIN_ROOT}/data plus ${CLAUDE_SKILL_DIR}/scripts.\n"
                  "Cost $1.00. Escaped \\$5.\n!`echo context`\n```sh\necho $1 $ARGUMENTS\n```\n")
        self.go(name="nou")
        md = (self.plugin / "skills/review/SKILL.md").read_text(encoding="utf-8")
        for text in ("Use {{argument_1}} on `{{argument_2}}` for {{user_arguments}} and {{argument_1}} or {{argument_2}}.",
                     "$nou:review","../../data","./scripts","Cost $1.00","\\$5","echo $1 $ARGUMENTS"):
            self.assertIn(text,md)
        self.assertNotIn("!`echo",md)
        self.assertTrue(self.report.count("review"))

    def test_yaml_repair_and_duplicate_names(self):
        self.file("skills/a/SKILL.md",SKILL.replace("Rezumă","Test: rezumă"))
        self.file("skills/b/SKILL.md",SKILL)
        self.go()
        self.assertEqual(self.pkg.skills,["text","text-2"])
        self.assertFalse(self.report.count("error"))

    def test_bad_metadata_blocks_install_and_is_reported(self):
        self.file("skills/a/SKILL.md",SKILL)
        self.file("skills/b/SKILL.md","---\nname: abc\nname: duplicate\n---\nRun.")
        self.file("skills/c/SKILL.md","---\nname: unfinished")
        self.file("skills/d/SKILL.md","---\nname: blank\n---\n")
        self.go()
        self.assertEqual(self.pkg.skills,["text"])
        self.assertEqual(self.report.count("error"),3)
        self.pkg.verification = "ok"
        self.assertFalse(self.pkg.installable)

    def test_no_aliases_or_python_loaders(self):
        for invalid in ("data: &anchor [one]\nalias: *anchor\n","bad: !!python/object/apply:print [hi]"):
            with self.assertRaises(ConversionError):
                read_yaml(invalid)

    def test_project_dot_claude_skips_other_project_files(self):
        self.file(".claude/skills/a/SKILL.md",SKILL)
        self.file(".claude/commands/short.md","Summarize.")
        self.file("scripts/private.py","print('private')")
        self.go()
        self.assertCountEqual(self.pkg.skills,["text","short"])
        self.assertFalse((self.plugin / "scripts/private.py").exists())

    def test_prefer_native_manifest(self):
        self.file(".claude-plugin/plugin.json",{"name":"ignore"})
        path = self.file(".codex-plugin/plugin.json",{"name":"nat","version":"2.1.3","skills":"./codex-skills"})
        self.file("codex-skills/text/SKILL.md",SKILL)
        self.file("commands/other.md","Other.")
        self.go(path)
        self.assertEqual(self.pkg.skills,["text"])
        self.assertEqual(self.pkg.name,"nat")
        self.assertEqual((self.plugin / "codex-skills/text/SKILL.md").read_text(encoding="utf-8"),SKILL)

    def test_native_root_skill_with_manifest(self):
        self.file(".claude-plugin/plugin.json",{"name":"bundle"})
        self.file("SKILL.md",SKILL)
        self.go()
        self.assertEqual(self.pkg.skills,["text"])

    def test_shared_marketplace_limits_each_entry(self):
        path = self.file(".claude-plugin/marketplace.json",{"name":"collection","plugins":[
            {"name":"same","source":"./","skills":["./skills/a"]},
            {"name":"same","source":"./","skills":["./skills/b"]},
            {"name":"remote","source":{"source":"github","repo":"someone/example"}}]})
        self.file("skills/a/SKILL.md",SKILL)
        self.file("skills/b/SKILL.md",SKILL.replace("name: text","name: other"))
        self.go(path)
        self.assertEqual([(p.name,p.skills) for p in self.report.active],[("same",["text"]),("same-2",["other"])])
        self.assertEqual(self.report.count("manual"),1)
        self.assertFalse((self.plugin / "skills/other").exists())
        self.assertEqual(len(read_json(self.target / INDEX)["plugins"]),2)

    def test_single_catalog_file_without_wrapper(self):
        path = self.file("marketplace.json",{"plugins":[{"name":"local","source":"./inner"}]})
        self.file("inner/skills/text/SKILL.md",SKILL)
        self.go(path)
        self.assertEqual(self.pkg.name,"local")

    def test_external_only_catalog_generates_only_report(self):
        self.file("marketplace.json",{"plugins":[{"name":"elsewhere","source":"https://example.invalid/test"}]})
        self.go()
        self.assertFalse(self.report.active)
        self.assertFalse((self.target / INDEX).exists())
        self.assertTrue(self.report.count("error"))

    def test_new_target_each_time_and_spaces(self):
        self.file("SKILL.md",SKILL)
        self.go()
        old = self.target
        digest = fingerprint(old)
        self.go()
        self.assertNotEqual(old,self.target)
        self.assertEqual(digest,fingerprint(old))
        with self.assertRaises(ConversionError):
            convert(str(self.src),self.src / "generated",verify=False)

    def test_missing_source_and_unsupported_input(self):
        for path in (self.src / "missing",self.src,self.file("test.txt","hello")):
            with self.assertRaises(ConversionError):
                self.go(path)

    def test_cli_json_strict_and_no_verification(self):
        self.file("SKILL.md",SKILL)
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf):
            status=convertor.run([str(self.src),"-o",str(self.out),"--json","--no-verify","--strict"])
        self.assertEqual(status,2)
        self.assertEqual(json.loads(buf.getvalue())["totals"]["skills"],1)
        self.assertIsNone(json.loads(buf.getvalue())["installed"])

    def test_cli_unavailable(self):
        self.file("SKILL.md",SKILL)
        with patch("codex_cli.locate",return_value=None):
            self.go(verify=True)
        self.assertEqual(self.pkg.verification,"unavailable")
        self.assertFalse(self.pkg.installable)
        with self.assertRaises(ConversionError):
            codex_cli.install(self.target,self.report,self.pkg,client=object())
