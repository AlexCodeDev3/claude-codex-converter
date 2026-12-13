"""Regression coverage for Claude-only configuration and platform differences."""
from test_converter import Fixture, SKILL, read_json
import plistlib


class RuntimeDifferences(Fixture):
    def test_config_explains_missing_fields_without_values(self):
        self.file(".claude-plugin/plugin.json",{"name":"exemplu","userConfig":{
            "api_key":{"default":"PRIVATE_DEFAULT_VALUE"},
            "projectRoot":{"type":"directory"}}})
        self.file("skills/text/SKILL.md",SKILL+"\nUse ${user_config.projectRoot} with $CLAUDE_PROJECT_DIR.\n")
        self.go()
        text=(self.plugin/"skills/text/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Declared references: projectRoot",text)
        self.assertIn("agreed persistent directory",text)
        self.assertIn("api_key",self.report.markdown())
        self.assertNotIn("PRIVATE_DEFAULT_VALUE","".join(p.read_text(encoding="utf-8")
                          for p in self.target.rglob("*") if p.is_file()))

    def test_role_preserves_advisory_turn_budget_and_protects_claude_examples(self):
        self.file("agents/editor.md","---\nname: editor\ndescription: Check text.\nmaxTurns: 7\n---\n"
                  "Read .claude/config.json and run `claude mcp list`.")
        self.go()
        text=(self.plugin/"skills/editor/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("original budget of 7 turns",text)
        self.assertIn("claude mcp list",text)
        self.assertIn("Do not copy Claude settings",text)
        self.assertIn("maxTurns",self.report.markdown())

    def test_system_catalog_source_never_runs_or_echoes_command(self):
        self.file(".claude-plugin/marketplace.json",{"name":"sample","plugins":[
            {"name":"demo","source":"./demo"},
            {"name":"mac","source":{"source":"command","command":f'echo UNPRINTED_COMMAND > "{self.sentinel}"'}}]})
        self.file("demo/skills/demo/SKILL.md",SKILL)
        self.go()
        self.assertEqual(len(self.report.active),1)
        self.assertIn("comandă de sistem",self.report.markdown())
        self.assertNotIn("UNPRINTED_COMMAND",self.report.markdown())
        self.assertFalse(self.sentinel.exists())

    def test_windows_hook_data_paths_and_conditional_execution(self):
        self.file("hooks/hooks.json",{"hooks":{"SessionStart":[{"hooks":[
            {"type":"command","command":'echo "$CLAUDE_PLUGIN_DATA"',
             "commandWindows":'Write-Output "$env:CLAUDE_PLUGIN_DATA $env:claude_plugin_root"'},
            {"type":"command","command":"echo skip","if":"conditional","asyncRewake":True},
            {"type":"command","command":"echo skip","commandWindows":"echo $env:CLAUDE_SESSION_ID"}]}]}})
        self.go()
        self.assertEqual(self.pkg.hooks,["SessionStart"])
        actions=read_json(self.plugin/"hooks/hooks.json")["hooks"]["SessionStart"][0]["hooks"]
        self.assertEqual(actions,[{"type":"command","command":'echo "${PLUGIN_DATA}"',
                                   "commandWindows":'Write-Output "$env:PLUGIN_DATA $env:PLUGIN_ROOT"'}])
        self.assertIn("asyncRewake",self.report.markdown())

    def test_invalid_xml_characters_cannot_break_cli_palettes(self):
        self.file(".claude-plugin/plugin.json",{"name":"colors","themes":[
            {"id":"dark","title":"Dark\u0003\ufffe\u2066","background":"#07121f"}]})
        self.go()
        folder=(self.plugin/self.pkg.gallery).parent
        self.assertEqual(plistlib.loads((folder/"dark.tmTheme").read_bytes())["name"],"Dark")
