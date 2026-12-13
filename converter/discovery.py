"""Choose package and component boundaries without assuming a fixed repo layout."""
from __future__ import annotations

import os
import shutil
import stat
from dataclasses import dataclass, field
from pathlib import Path

from model import Package, Report
from skills import parse_entry
from sources import (ConversionError, MAX_FILES, MAX_SINGLE, MAX_TOTAL, SKIP_DIRS, catalog_url, child,
                     is_private, linked, read_json, safe_parts, slug)

NATIVE = ".codex-plugin/plugin.json"
CLAUDE = ".claude-plugin/plugin.json"
MARKETS = (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json", "marketplace.json")
STRUCTURAL = ("skills", "commands", "agents", "hooks/hooks.json", ".mcp.json", ".lsp.json",
              "output-styles","hooks/themes.ts")
SUPPORT = {"scripts", "assets", "references", "resources", "templates", "examples", "hooks", "src",
           "lib", "docs", "bin", "tools", "data", "dist", "build", "config", "adapters", "vendor",
           "static", "server", "servers", "mcp", "mcp-servers", "prompts", "schemas", "images"}
NOTICE = ("license", "licensing", "notice", "readme", "copying", "third_party", "copyright", "changelog")
IGNORE = SKIP_DIRS | {".github", ".gitlab", ".claude", ".codex", ".agents", ".claude-plugin",
                      ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".config", ".docker"}
CONTROL = {"plugin.json", "marketplace.json", ".mcp.json", ".app.json", ".lsp.json",
           "settings.json", "hooks.json", "claude.md", "agents.md", ".gitignore", ".gitattributes"}


@dataclass
class Source:
    root: Path
    name: str
    manifest: dict = field(default_factory=dict)
    native: bool = False
    declared: bool = False
    selected: bool = False
    single: Path | None = None
    explicit_file: bool = False
    kind: str = "skill"
    loose: bool = False


def exists(root, value):
    return child(root, value, must_exist=False).exists()


def identify(root: Path, override=None, fallback=None):
    if not root.is_dir():
        raise ConversionError("Sursa unui plugin trebuie să fie un director.")
    override = override or {}
    path = next((child(root, x) for x in (NATIVE, CLAUDE, "plugin.json") if exists(root, x)), None)
    native = bool(path and path.parent.name == ".codex-plugin")
    manifest = read_json(path) if path else {}
    selected = bool(not native and any(k in override for k in ("skills","commands","agents","hooks","mcpServers",
                                                               "lspServers","outputStyles","themes")))
    if not native:
        manifest = {**override, **manifest}
    name = str(manifest.get("name") or override.get("name") or fallback or root.name)
    source = Source(root, name, manifest, native, bool(path), selected)
    if not path and not selected and exists(root, "SKILL.md"):
        source.single = child(root, "SKILL.md")
    if not path and not selected and not source.single and root.name.lower() in ("commands", "agents", "output-styles"):
        source.kind = "style" if root.name.lower() == "output-styles" else root.name.lower()[:-1]
        source.loose = True
    return source


def catalog(root: Path, file: Path, report: Report):
    items = read_json(file).get("plugins")
    if not isinstance(items, list) or not items or len(items) > 400:
        raise ConversionError("Catalogul trebuie să declare între 1 și 400 de pluginuri.")
    results = []
    for pos, entry in enumerate(items):
        if not isinstance(entry, dict):
            report.note("manual", f"Plugin {pos + 1}", "Declarație invalidă în catalog.")
            continue
        name = slug(entry.get("name", f"plugin-{pos + 1}"))
        location = entry.get("source", "./")
        if isinstance(location, dict) and location.get("source") == "local":
            location = location.get("path")
        if not isinstance(location, str) or "://" in location or location.startswith("git@"):
            link = catalog_url(location)
            if link:
                report.external.append({"name":name,"url":link})
            elif isinstance(location, dict) and location.get("source") == "command":
                report.note("manual", name, "Sursa folosește o comandă de sistem. Nu am executat-o. "
                            "Pe platforma compatibilă obține folderul pluginului și importă-l separat.")
            else:
                report.note("manual", name, "Sursă externă omisă. Importă separat folderul acelui plugin.")
            continue
        try:
            target = child(root, location)
            results.append(identify(target, entry))
        except ConversionError as exc:
            report.note("error", name, str(exc))
    if report.external:
        report.note("manual", "Surse externe", f"{len(report.external)} surse publice separate. "
                    "Alege individual din lista de linkuri din raport. Nu le-am descărcat.")
    return results


def discover(path: Path, report: Report):
    if path.is_file():
        if path.name.lower() in {".lsp.json",".mcp.json"}:
            key = "lspServers" if path.name.lower() == ".lsp.json" else "mcpServers"
            return [Source(path.parent,path.parent.name,{key:path.name},selected=True,explicit_file=True)]
        if path.name.lower() == "marketplace.json":
            base = path.parent
            if base.name == ".claude-plugin":
                base = base.parent
            elif base.parts[-2:] == (".agents","plugins"):
                base = base.parent.parent
            return catalog(base, path, report)
        if path.suffix.lower() != ".md":
            raise ConversionError("Alege SKILL.md, o comandă .md, plugin.json, marketplace.json, ZIP sau un folder.")
        skill = path.name.lower() == "skill.md"
        kind = "skill" if skill else "agent" if path.parent.name.lower() == "agents" else "command"
        if not skill and path.parent.name.lower() == "output-styles":
            kind = "style"
        return [Source(path.parent, path.parent.name if skill else path.stem,
                       single=path, explicit_file=True, kind=kind)]
    if not path.is_dir() or path.parent == path:
        raise ConversionError("Selectează folderul unui plugin sau al unui skill.")
    if path.name.lower() in {".codex", ".ssh", ".aws", ".gnupg"} or path.resolve() == Path.home().resolve():
        raise ConversionError("Alege un folder de pluginuri sau skill-uri, în afara datelor de profil.")
    if any(exists(path, x) for x in (NATIVE, CLAUDE, "plugin.json", "SKILL.md")):
        return [identify(path)]
    for place in MARKETS:
        if exists(path, place):
            return catalog(path, child(path, place), report)
    if path.name.lower() in {"agents", "commands", "output-styles"}:
        return [identify(path)]
    if exists(path, ".claude") and any(exists(child(path, ".claude"), s) for s in STRUCTURAL):
        report.note("info", "Proiect", "Am selectat extensiile din .claude și am exclus fișierele private ale proiectului.")
        return [identify(child(path, ".claude"), fallback=path.name)]
    if any(exists(path, x) for x in STRUCTURAL):
        base = identify(path)
        if path.name == ".claude":
            base.name = path.parent.name
        return [base]
    collection = child(path, "plugins") if exists(path, "plugins") and child(path, "plugins").is_dir() else path
    candidates = []
    folders = []
    for item in sorted(collection.iterdir()):
        if item.name.startswith(".") or item.name.lower() in IGNORE or linked(item) or not item.is_dir():
            continue
        if any(exists(item, x) for x in (NATIVE, CLAUDE, "plugin.json")):
            candidates.append(identify(item))
        elif exists(item, "SKILL.md"):
            folders.append("./" + item.name)
    if folders:
        candidates.append(Source(collection, path.parent.name if path.name == "skills" else path.name,
                                 {"skills":folders}, selected=True))
    if len(candidates) > 400:
        raise ConversionError("Prea multe pluginuri. Alege un subfolder.")
    if not candidates:
        raise ConversionError("Nu am găsit pluginuri, skill-uri sau comenzi. Alege folderul care conține SKILL.md, "
                              "skills, commands ori .claude-plugin.")
    return candidates


def scan_tree(root, package: Package, *, skip=frozenset(), permit=None, depth=0):
    if depth > 50:
        raise ConversionError("Structură de directoare prea adâncă.")
    for path in sorted(root.iterdir(), key=lambda p:p.name.casefold()):
        if path in skip or (depth == 0 and permit and not permit(path)):
            continue
        key = path.name.lower()
        if key in IGNORE or key.endswith("-plugin") and key.startswith(".") and key != ".codex-plugin":
            continue
        if is_private(path):
            package.note("review", "Fișiere", "Am exclus fișiere cu nume asociate datelor private. Verifică variabilele de mediu.")
            continue
        if linked(path):
            package.note("review", "Fișiere", "Am exclus legături simbolice sau directoare redirecționate.")
            continue
        if key in {"thumbs.db", ".ds_store"} or key.endswith((".pyc", ".pyo")):
            continue
        safe_parts(path.name)
        mode = path.stat().st_mode
        if stat.S_ISDIR(mode):
            yield from scan_tree(path, package, skip=skip, depth=depth+1)
        elif stat.S_ISREG(mode):
            yield path


class CopyBudget:
    def __init__(self):
        self.size = 0
        self.count = 0

    def copy(self, src, dest):
        size = src.stat().st_size
        self.count += 1
        self.size += size
        if self.count > MAX_FILES or size > MAX_SINGLE or self.size > MAX_TOTAL:
            raise ConversionError("Volumul resurselor este prea mare. Alege un plugin mai mic.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            if dest.is_file() and os.path.samefile(src, dest):
                return
            raise ConversionError(f"Două fișiere au aceeași destinație — {dest.name}.")
        shutil.copyfile(src, dest)
        if os.name != "nt" and src.stat().st_mode & 0o111:
            dest.chmod(0o755)


def resource_allowed(path):
    key = path.name.lower()
    return (key in SUPPORT or key.startswith(NOTICE) or key in
            {"package.json","package-lock.json","pyproject.toml","requirements.txt","yarn.lock",
             "pnpm-lock.yaml","uv.lock","bun.lock","cargo.toml","go.mod","tsconfig.json"})


def copy_support(source, dest, omit, package, budget):
    if source.single or source.loose or source.explicit_file:
        return
    root = source.root
    for part in (*CONTROL, "commands", "agents", "skills", "output-styles", "hooks/hooks.json", ".codex-plugin/plugin.json"):
        omit.add(root / part)
    if not source.native:
        omit.add(root / ".codex-plugin")
    def applicable(p):
        return (source.declared and (not p.name.startswith(".") or p.name == ".codex-plugin")
                or resource_allowed(p))
    for file in scan_tree(root, package, skip=omit, permit=applicable):
        if file.name.lower() == "skill.md" or is_private(file):
            continue
        budget.copy(file, dest / file.relative_to(root))


def copy_skill(entry, source, folder, package, budget, omitted_configs=frozenset()):
    if entry.kind != "skill" or not entry.source:
        return
    base = entry.source.parent
    def permit(p):
        if p.name.lower() in CONTROL | {"skill.md",".codex-plugin"}:
            return False
        if base == source.root and (source.explicit_file or source.declared):
            return resource_allowed(p) or p.name == "agents" or (
                p.is_file() and p.name in entry.body and not p.name.startswith("."))
        return not p.name.startswith(".")
    for file in scan_tree(base, package, permit=permit, skip=omitted_configs):
        if file.name.lower() == "skill.md":
            continue
        budget.copy(file, folder / file.relative_to(base))


def entries(source: Source, package: Package, omit: set):
    result, seen, used = [], set(), set()
    root = source.root
    def add(kind, path, proposed, inline=None, options=None):
        where = path.relative_to(root).as_posix() if path else f"{kind}/{slug(proposed)}"
        if path and path in seen:
            return
        if path:
            seen.add(path)
        if len(result) >= 1200:
            raise ConversionError("Prea multe skill-uri. Selectează un subfolder.")
        try:
            if inline is None and path is None:
                raise ConversionError("Conținutul declarat în manifest este gol.")
            result.append(parse_entry(package, used, kind, where, path, proposed, inline, options))
        except ConversionError as exc:
            package.note("error", where, str(exc))
    if source.single:
        add(source.kind, source.single, source.name)
        return result
    for kind in ("skill", "command", "agent", "style"):
        key = "outputStyles" if kind == "style" else kind + "s"
        default = "output-styles" if kind == "style" else key
        if source.native and kind != "skill" or source.loose and source.kind != kind:
            continue
        declared = source.manifest.get(key, [])
        if isinstance(declared, dict) and kind == "command":
            for name, spec in declared.items():
                if isinstance(spec, str):
                    spec = {"source": spec}
                if not isinstance(spec, dict):
                    package.note("manual", key, "Comandă din manifest cu structură necunoscută.")
                    continue
                if "content" in spec:
                    add(kind, None, name, spec["content"], spec)
                elif isinstance(spec.get("source"), str):
                    path = child(root, spec["source"])
                    omit.add(path)
                    add(kind, path, name, options=spec)
                else:
                    package.note("manual", key, "Comandă fără source sau content.")
            continue
        paths = list(declared) if isinstance(declared, list) else [declared]
        if source.loose:
            paths = ["."]
        elif kind == "skill" and not source.selected and key not in source.manifest and exists(root, "SKILL.md"):
            paths.insert(0, "SKILL.md")
            if exists(root, key):
                paths.append(key)
        elif not source.selected and exists(root, default) and (key not in source.manifest or kind == "skill" and not source.native):
            paths.insert(0, default)
        for location in paths:
            if not isinstance(location, str):
                package.note("manual", key, "Calea componentei trebuie să fie text.")
                continue
            base = child(root, location, must_exist=False)
            if not base.exists():
                package.note("manual", key, f"Calea declarată lipsește — {location}.")
                continue
            if base != root:
                omit.add(base)
            if base.is_file():
                files = [base]
            elif kind == "skill" and exists(base, "SKILL.md"):
                files = [child(base, "SKILL.md")]
            else:
                files = [p for p in scan_tree(base, package)
                         if (p.name.lower() == "skill.md" if kind == "skill" else p.suffix.lower() == ".md")]
                if kind == "skill":
                    # Nested samples in references and test fixtures belong to the enclosing skill.
                    parents = {p.parent for p in files}
                    files = [p for p in files if not any(a in parents for a in p.parent.parents)]
            if not files and location in ([declared] if isinstance(declared, str) else paths):
                package.note("review", key, f"Niciun fișier Markdown potrivit în {location}.")
            for file in files:
                if file.suffix.lower() != ".md":
                    package.note("manual", key, f"Format necunoscut în {file.name}.")
                    continue
                proposed = file.parent.name if kind == "skill" else file.stem
                add(kind, file, proposed)
    return result
