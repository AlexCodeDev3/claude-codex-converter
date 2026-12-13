"""Use the Codex CLI as a reader, and as an installer only on explicit request."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from model import INDEX, VERSION, Package, Report, fingerprint
from sources import ConversionError

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def locate():
    candidates = []
    executable = "codex.exe" if os.name == "nt" else "codex"
    for folder in os.get_exec_path():
        base = Path(folder.strip('"'))
        if not base.is_absolute() or base == Path.cwd():
            continue
        path = base / executable
        if path.is_file() and os.access(path, os.X_OK):
            return path
        if os.name == "nt" and (base / "codex.cmd").is_file():
            candidates.extend((base / "node_modules/@openai/codex/node_modules/@openai").glob(
                "codex-win32-*/vendor/*/bin/codex.exe"))
    if os.name == "nt":
        for key in ("ProgramW6432", "ProgramFiles"):
            if key in os.environ:
                try:
                    candidates.extend((Path(os.environ[key]) / "WindowsApps").glob(
                        "OpenAI.Codex_*/app/resources/codex.exe"))
                except OSError:
                    pass
        if "LOCALAPPDATA" in os.environ:
            base = Path(os.environ["LOCALAPPDATA"])
            candidates.extend((base / "OpenAI/Codex/bin").glob("*/codex.exe"))
    return next((p for p in candidates if p.is_file()), None)


@contextmanager
def sandbox_profile():
    folder = tempfile.TemporaryDirectory(prefix="cc-check-", ignore_cleanup_errors=True)
    root = Path(folder.name).resolve()
    home = root / "profile"
    home.mkdir()
    try:
        yield root, dict(os.environ, CODEX_HOME=str(home))
    finally:
        # Windows can briefly retain SQLite/WAL handles as the app server exits.
        for delay in (0, .12, .35, .65):
            if not root.is_dir():
                break
            if delay:
                time.sleep(delay)
            folder.cleanup()


class Codex:
    def __init__(self, exe: Path, cwd: Path, env=None):
        self.exe = str(exe)
        self.cwd = cwd
        self.env = env
        self.options = dict(cwd=cwd, env=env, encoding="utf-8", errors="replace", creationflags=FLAGS)

    def cli(self, *args, timeout=40):
        try:
            run = subprocess.run([self.exe, *args], capture_output=True, timeout=timeout,
                                 stdin=subprocess.DEVNULL, **self.options)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ConversionError("Codex CLI nu răspunde. Verifică instalarea și încearcă din nou.") from exc
        if run.returncode:
            # Never include raw output. Some CLI errors contain the entire source configuration.
            raise ConversionError(f"Codex a refuzat operația {' '.join(args[:2])} (cod {run.returncode}).")
        if "--json" not in args:
            return run.stdout.strip()[:120]
        try:
            return json.loads(run.stdout)
        except ValueError as exc:
            raise ConversionError("Codex CLI a returnat un răspuns JSON neașteptat.") from exc

    @contextmanager
    def server(self):
        try:
            process = subprocess.Popen([self.exe, "app-server", "--stdio"], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **self.options)
        except OSError as exc:
            raise ConversionError("Nu am putut lansa serviciul local Codex.") from exc
        counter = 0

        def request(method, params, notify=False):
            nonlocal counter
            counter += 1
            query = {"method": method, "params": params}
            if not notify:
                query["id"] = counter
            timer = threading.Timer(240 if method == "mcpServer/tool/call" else 25, process.kill)
            timer.daemon = True
            timer.start()
            try:
                process.stdin.write(json.dumps(query) + "\n")
                process.stdin.flush()
                if notify:
                    return
                for line in process.stdout:
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(obj, dict) or obj.get("id") != counter or "method" in obj:
                        continue
                    if "error" in obj:
                        raise ConversionError(f"Codex nu a acceptat cererea {method}. Verifică versiunea și manifestul.")
                    return obj.get("result") or {}
                raise ConversionError(f"Serviciul Codex s-a închis sau a expirat timpul pentru {method}.")
            except OSError as exc:
                raise ConversionError("Comunicarea cu serviciul local Codex s-a întrerupt.") from exc
            finally:
                timer.cancel()

        try:
            request("initialize", {"clientInfo": {"name": "claude_codex_import", "version": VERSION},
                                   "capabilities": {"experimentalApi": True}})
            request("initialized", {}, notify=True)
            yield request
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()


def check_package(rpc, index, package):
    response = rpc("plugin/read", {"marketplacePath":str(index), "pluginName":package.name})
    plugin = response.get("plugin")
    if not isinstance(plugin, dict):
        raise ConversionError("Codex nu a returnat datele pluginului.")
    skill_names = sorted(str(s.get("name", "")) for s in plugin.get("skills", []) if s.get("enabled", True))
    hooks = sorted(str(item.get("eventName","")).casefold() for item in plugin.get("hooks", []))
    servers = sorted(plugin.get("mcpServers", []))
    package.detected = {"skills": skill_names, "mcp": servers, "hooks": hooks}
    expected = {"skills":sorted(f"{package.name}:{name}" for name in package.skills),
                "mcp":sorted(package.servers), "hooks":sorted(h.casefold() for h in package.hooks)}
    issues = [key for key, value in expected.items() if value != package.detected[key]]
    if issues:
        raise ConversionError("Codex a citit o listă diferită de cea generată pentru " + ", ".join(issues) + ".")
    package.verification = "ok"


def verify(root: Path, report: Report, progress):
    if not report.active:
        return
    exe = locate()
    if not exe:
        report.note("review", "Codex CLI", "Lipsește executabilul codex. Am verificat doar fișierele generate.")
        for package in report.active:
            package.verification = "unavailable"
        return
    try:
        with sandbox_profile() as (tmp, env):
            client = Codex(exe, tmp, env)
            report.codex = client.cli("--version")
            with client.server() as rpc:
                for pos, package in enumerate(report.active, 1):
                    progress(f"Codex verifică {package.name}  ·  {pos}/{len(report.active)}")
                    try:
                        check_package(rpc, root / INDEX, package)
                    except ConversionError as exc:
                        package.verification = "failed"
                        package.note("error", "Codex CLI", str(exc))
    except ConversionError as exc:
        report.note("review", "Codex CLI", str(exc))
        for package in report.active:
            if package.verification == "skipped":
                package.verification = "unavailable"


def install(root: Path, report: Report, package: Package, *, client=None):
    if not package.installable or package not in report.active:
        raise ConversionError("Poți instala numai un plugin recunoscut de Codex, fără erori.")
    if not report.digest or fingerprint(root, catalog=True) != report.digest:
        raise ConversionError("Conținutul s-a schimbat după verificare. Repetă conversia și inspectează rezultatul.")
    if client is None:
        exe = locate()
        if not exe:
            raise ConversionError("Nu am găsit Codex CLI.")
        with tempfile.TemporaryDirectory(prefix="cc-install-", ignore_cleanup_errors=True) as temp:
            return install(root, report, package, client=Codex(exe, Path(temp)))
    selector = f"{package.name}@{report.catalog}"
    def installed():
        return client.cli("plugin", "list", "--json").get("installed", [])
    previous = installed()
    for item in previous:
        other = item.get("pluginId", "")
        if other == selector and item.get("installed",True):
            raise ConversionError(f"{selector} este deja instalat.")
        if other.split("@")[0] == package.name and item.get("installed",True) and item.get("enabled", True):
            raise ConversionError(f"Există deja un plugin activ cu acest nume ({other}). Alege alt nume la conversie.")
    added = client.cli("plugin","marketplace","add",str(root),"--json")
    if added.get("marketplaceName") != report.catalog:
        raise ConversionError("Catalogul înregistrat de Codex are un nume diferit. Instalarea a fost oprită.")
    if added.get("installedRoot") and Path(added["installedRoot"]).resolve() != root.resolve():
        raise ConversionError("Există deja un catalog cu acest nume din altă locație.")
    try:
        result = client.cli("plugin", "add", selector, "--json")
    except ConversionError as exc:
        raise ConversionError(f"{exc} Catalogul {report.catalog} este înregistrat. Verifică lista din Codex.") from exc
    if result.get("pluginId") != selector or not any(
            x.get("pluginId") == selector and x.get("enabled") and x.get("installed", True) for x in installed()):
        raise ConversionError("Codex a primit cererea, dar nu am putut confirma activarea. Verifică lista de pluginuri.")
    return selector
