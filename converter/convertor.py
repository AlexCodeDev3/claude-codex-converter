"""Claude → Codex. Double-click to use the GUI or pass a source to the command line."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import codex_cli
from engine import convert
from model import VERSION
from sources import ConversionError


def default_folder():
    location = Path(sys.executable) if getattr(sys, "frozen", False) else Path(__file__)
    return location.resolve().parent / "Conversii"


def run(argv):
    parser = argparse.ArgumentParser(prog="convertor",
        description="Transformă extensii Claude Code în pluginuri locale Codex. Fără instalare implicită.")
    parser.add_argument("sursa", nargs="?", help="folder, ZIP, fișier .md, manifest sau link public GitHub/GitLab")
    parser.add_argument("-o", "--output", default=str(default_folder()), help="folder în care se creează rezultatul")
    parser.add_argument("--name", default="", help="nume alternativ pentru un singur plugin")
    parser.add_argument("--gui", action="store_true", help="afișează interfața grafică")
    parser.add_argument("--no-verify", action="store_true", help="omite verificarea nativă prin Codex CLI")
    parser.add_argument("--skills-only", action="store_true", help="exclude hook-urile și serverele MCP din manifest")
    parser.add_argument("--strict", action="store_true", help="cod 2 pentru componente neverificate sau cu avertismente")
    parser.add_argument("--json", action="store_true", help="rezultat JSON pe stdout")
    parser.add_argument("--install", metavar="PLUGIN", help="instalează explicit un singur plugin verificat")
    parser.add_argument("--version", action="version", version=VERSION)
    opt = parser.parse_args(argv)
    if opt.gui or not argv or (getattr(sys, "frozen", False) and len(argv)==1 and opt.sursa):
        from window import launch
        launch(opt.sursa or "", opt.output, opt.name, opt.skills_only)
        return 0
    if not opt.sursa:
        parser.error("Lipsește sursa.")
    if opt.install and opt.no_verify:
        parser.error("Instalarea are nevoie de verificarea Codex.")
    def emit(message, stream=sys.stdout):
        if stream is not None:
            print(message, file=stream, flush=True)
    try:
        def update(s):
            if not opt.json:
                emit(s, sys.stderr)
        path, report = convert(opt.sursa, opt.output, name=opt.name, verify=not opt.no_verify,
                               skills_only=opt.skills_only, progress=update)
        totals = report.totals()
        status = 1 if totals["errors"] or not report.active else 2 if opt.strict and not report.clean() else 0
        installed = None
        if opt.install and not status:
            package = next((p for p in report.active if p.name == opt.install),None)
            if not package:
                raise ConversionError("Pluginul ales nu apare în catalog. Consultă raportul din " + str(path))
            installed = codex_cli.install(path, report, package)
        if opt.json:
            emit(json.dumps({"folder":str(path),"catalog":report.catalog,"plugins":[p.name for p in report.active],
                             "installed":installed,"totals":totals,"code":status}, ensure_ascii=False))
        else:
            emit(f"{totals['verified']}/{totals['plugins']} pluginuri recunoscute de Codex · "
                 f"{totals['skills']} skill-uri · {totals['mcp']} MCP · {totals['hooks']} hook-uri")
            emit(f"De adaptat {totals['manual']} · De verificat {totals['review']} · Erori {totals['errors']}")
            emit(str(path / "raport.md"))
            if installed:
                emit(f"Instalat {installed}. Deschide un chat nou.")
        return status
    except (OSError, ValueError, ConversionError) as exc:
        if opt.json:
            emit(json.dumps({"code":1,"error":str(exc)}, ensure_ascii=False))
        else:
            emit("Eroare — " + str(exc), sys.stderr)
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(run(sys.argv[1:]))
