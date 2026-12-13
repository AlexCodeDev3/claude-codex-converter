<div align="center">

# Claude → Codex Converter

**Bring Claude Code extensions into your Codex workflow.**

Convert skills, commands, agents, hooks, MCP/LSP integrations, and plugin catalogs into local Codex-compatible packages—with a Windows desktop app and a report that shows what needs review.

[![Latest release](https://img.shields.io/github/v/release/AlexCodeDev3/claude-codex-converter?display_name=tag&style=flat-square&color=5b63f6)](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest)
[![Platform](https://img.shields.io/badge/platform-Windows-1685d1?style=flat-square)](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest)
[![Language](https://img.shields.io/badge/language-Python-3776ab?style=flat-square)](https://www.python.org/)

<br>

[⬇ Download the app](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest/download/Claude-Codex.exe) · [Try the example](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest/download/Exemplu-Atelier.zip) · [Compatibility report](docs/Compatibilitate.html) · [Romanian](README.ro.md)

<br>

![Claude Code extensions flowing through a converter into Codex packages](docs/converter-banner.png)

</div>

## Get started

1. Download **Claude-Codex.exe** and **Exemplu-Atelier.zip** from the [latest release](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest).
2. Open the app and choose the example archive to try a conversion.
3. Choose your own local folder, archive, file, or public HTTPS GitHub/GitLab URL. Review the report and generated files before installing anything.

The desktop executable bundles Python. Generated MCP/LSP bridge scripts require Python 3.10+ and the dependencies of the server you choose to run; the converter does not install those dependencies.

## What it handles

| Claude Code input | Codex output |
| --- | --- |
| Skills, commands, and agents | Codex skill/plugin package structure |
| Hooks and plugin catalogs | Recognized settings plus compatibility notes |
| MCP and LSP configuration | Adapted configuration and optional bridge scripts |
| Local files or public Git repositories | A conversion report with items to review |

See the [interactive compatibility report](docs/Compatibilitate.html) for the recognition and adaptation details. A recognized item is not proof that it will run unchanged: some extensions depend on Claude-specific APIs, credentials, services, hooks, or operating-system commands.

## Included

- **Windows desktop app** — convert a folder, archive, file, or public repository URL.
- **Codex converter skill** — [installable package](release/Claude-Codex-Plugin.zip) for guided conversion from Codex.
- **Example and guide** — [sample archive](release/Exemplu-Atelier.zip) and [Romanian setup guide](docs/Ghid-Claude-Codex.md).
- **Compatibility report** — inspect recognized features and manual review items before use.

## Build from source

Requires Python 3.10+. Building the desktop executable requires Windows.

```powershell
python -m unittest discover -s converter/tests -v
python -m pip install pyinstaller
python converter/build_windows.py --out release --work build
```

The YAML parser is vendored under `converter/yaml`; its license is included as `converter/yaml/LICENSE`.

## Safety and limitations

> This is a community project and is not affiliated with or endorsed by Anthropic or OpenAI. Conversion does not guarantee identical behavior. Review generated files, permissions, scripts, and credentials before installing or running an extension.

## Feedback

Please [open an issue](https://github.com/AlexCodeDev3/claude-codex-converter/issues) with the source type, Codex version, converter version, and a redacted report excerpt. Do not attach API keys, private archives, or proprietary plugin code. Reproducible bug reports and pull requests are welcome.
