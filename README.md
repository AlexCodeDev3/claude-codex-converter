# Claude → Codex Converter

![Illustration of extension packages being converted into Codex compatible packages](docs/converter-banner.png)

Convert Claude Code skills, commands, agents, hooks, MCP servers, LSP configurations, and plugin catalogs into local Codex plugin packages. Includes a Windows desktop app, a Codex skill plugin, and an interactive compatibility report.

> This is a community tool, not affiliated with or endorsed by Anthropic or OpenAI. Conversion does not guarantee identical behavior. Review generated files, permissions, scripts, and credentials before installing any plugin.

## Try it on Windows

1. Download `Claude-Codex.exe`, `Exemplu-Atelier.zip`, and `Ghid-Claude-Codex.md` from the [latest release](../../releases/latest).
2. Open the executable and select the example ZIP to see a safe sample conversion.
3. To import your own extension, provide a local folder/archive/file or a public HTTPS GitHub/GitLab URL. Inspect the report before installing.

The desktop executable bundles Python. Generated MCP/LSP bridge scripts require Python 3.10+ and the relevant server dependencies when you choose to use those integrations. The converter does not install those dependencies for you.

## Download and compatibility report

- [Interactive compatibility report](docs/Compatibilitate.html)
- [Romanian guide](docs/Ghid-Claude-Codex.md)
- [Codex converter plugin package](release/Claude-Codex-Plugin.zip)
- [Example package](release/Exemplu-Atelier.zip)

The report records what the converter recognized and what needs manual adaptation or review. Recognition is not a guarantee of runtime compatibility. Some features depend on Claude-specific APIs, credentials, services, hooks, or operating-system commands.

## Build from source

Requires Python 3.10+ and Windows for the desktop build.

```powershell
python -m unittest discover -s converter/tests -v
python -m pip install pyinstaller
python converter/build_windows.py --out release --work build
```

The YAML parser is vendored under `converter/yaml`; its license is included as `converter/yaml/LICENSE`.

## Feedback and contributions

Please open an issue with the source type, Codex version, converter version, and a redacted report excerpt. Do not attach API keys, private source archives, or proprietary plugin code. Pull requests and reproducible bug reports are welcome.

See [README.ro.md](README.ro.md) for Romanian.
