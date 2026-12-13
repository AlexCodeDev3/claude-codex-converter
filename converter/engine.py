"""Build a self-contained, local Codex marketplace in a new directory."""
from __future__ import annotations

import hashlib
import re
import tempfile
from pathlib import Path

import codex_cli
from adapters import adapt_languages, make_skill
from palettes import adapt_palettes
from discovery import CopyBudget, Source, copy_skill, copy_support, discover, entries, exists
from integrations import configurations, convert_hooks, convert_mcp
from model import INDEX, Package, Report, fingerprint
from skills import one_line, read_yaml, split_skill, without_tools, write_skill
from sources import ConversionError, child, read_json, read_text, slug, source_path, unique_name, write_json

KNOWN = {"name","version","description","author","homepage","repository","license","keywords","displayName",
         "source","strict","category","tags","skills","agents","commands","hooks","mcpServers","interface",
         "$schema","id","icon","iconUrl","logo","readme","lspServers","outputStyles","themes"}
OTHER = {
         "settings":"setări Claude", "userConfig":"opțiuni configurabile", "dependencies":"dependențe între pluginuri",
         "channels":"canale", "apps":"conexiuni de aplicații"}


def manifest_for(source, package):
    data = source.manifest
    desc = one_line(data.get("description")) or f"Imported workflow for {package.name}."
    display = one_line(data.get("displayName")) or package.name.replace("-", " ").title()
    version = one_line(data.get("version"))
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.-]+)?(?:\+[\w.-]+)?", version):
        if version:
            package.note("info", "plugin.json", "Am normalizat versiunea pachetului la 1.0.0.")
        version = "1.0.0"
    result = {"name":package.name, "version":version, "description":desc}
    for key in ("homepage","repository","license"):
        if isinstance(data.get(key), str):
            result[key] = data[key]
    author = data.get("author")
    if isinstance(author, str) and author.strip():
        result["author"] = {"name":author}
    if isinstance(author, dict) and isinstance(author.get("name"), str):
        result["author"] = {k:v for k,v in author.items() if k in ("name","url","email") and isinstance(v,str)}
    if isinstance(data.get("keywords"), list):
        result["keywords"] = [s for s in data["keywords"] if isinstance(s,str)]
    interface = {"displayName":display[:80], "shortDescription":desc[:140]}
    if source.native and isinstance(data.get("interface"), dict):
        interface.update(data["interface"])
        for field in ("composerIcon","logo"):
            if field in interface:
                try:
                    if not child(source.root, interface[field]).is_file():
                        raise ConversionError("Imagine invalidă.")
                except ConversionError:
                    interface.pop(field)
                    package.note("review", "plugin.json", f"Imaginea {field} lipsește sau folosește o cale externă.")
    result["interface"] = interface
    for key in sorted(set(data) - KNOWN):
        if key == "userConfig" and isinstance(data[key], dict):
            names = [name for name in data[key] if re.fullmatch(r"[a-zA-Z_][\w-]{0,63}", name)]
            label = " — " + ", ".join(names[:32]) if names else ""
            if len(names) < len(data[key]) or len(names) > 32:
                label += " (listă parțială)"
            package.note("manual", "plugin.json", "Codex nu afișează formularul userConfig" + label +
                         ". Furnizează local opțiunile necesare. Nu am copiat valorile implicite.")
            continue
        package.note("manual" if key in OTHER else "review", "plugin.json",
                     f"Nu am transferat câmpul {key}" + (f" ({OTHER[key]})." if key in OTHER else "."))
    for place, key in (("settings.json","settings"),(".app.json","apps")):
        if not source.single and not source.selected and key not in data and exists(source.root, place):
            package.note("manual", place, f"Configurează separat componenta pentru {OTHER[key]}.")
    return result


def build(source: Source, package: Package, folder: Path, budget: CopyBudget, skills_only=False):
    omit = set()
    root = source.root
    native = source.native
    result = manifest_for(source, package)
    if native:
        package.note("info", "plugin.json", "Am preferat manifestul Codex furnizat de autor.")
    all_entries = entries(source, package, omit)
    omitted_configs = set()
    languages = []
    static_styles = []
    aliases = {"":source.name}
    for item in all_entries:
        aliases.setdefault(item.original, item.name)
        if item.source and item.kind != "skill":
            aliases.setdefault(item.source.stem, item.name)
    if source.single and all_entries and not source.manifest.get("description"):
        result["description"] = one_line(all_entries[0].data["description"])
        result["interface"]["shortDescription"] = result["description"][:140]
    if not source.single and not source.loose:
        def configs(key, fallback):
            return configurations(root, source.manifest, key, fallback, omitted_configs, package,
                                  native, source.selected, skills_only)
        hooks = configurations(root, source.manifest, "hooks", "hooks/hooks.json",
                               omitted_configs, package, native, source.selected)
        if convert_hooks(hooks, folder, package, native, root, static_styles if skills_only else None):
            result["hooks"] = "./hooks/hooks.json"
        if convert_mcp(configs("mcpServers", ".mcp.json"), folder, package, root, native):
            result["mcpServers"] = "./.mcp.json"
        if not native:
            languages = list(configurations(root, source.manifest, "lspServers", ".lsp.json",
                                            omitted_configs, package, False, source.selected))
        elif "lspServers" in source.manifest:
            package.note("manual", "lspServers", "Manifestul Codex conține servere Claude. Convertește fișierul .lsp.json separat.")
        omit.update(omitted_configs)
    if all_entries:
        skill_dir = "skills"
        original_dir = source.manifest.get("skills")
        if native and isinstance(original_dir, str):
            base = child(root, original_dir, must_exist=False)
            if base.is_dir() and base != root and not base.name.startswith("."):
                skill_dir = base.relative_to(root).as_posix()
        result["skills"] = "./" + skill_dir + "/"
        for item in all_entries:
            target = folder / skill_dir / item.name
            copy_skill(item, source, target, package, budget, omitted_configs)
            if skills_only:
                without_tools(target, package, item.name)
            if native and item.source and item.original == item.name:
                budget.copy(item.source, target / "SKILL.md")
                package.skills.append(item.name)
            else:
                write_skill(package, item, aliases, target)
    for text in static_styles:
        stylename = unique_name("session-style", set(package.skills))
        make_skill(folder, package, stylename, "Apply this optional response style when explicitly requested.", text)
        result["skills"] = "./skills/"
        package.styles += 1
        package.note("review", stylename, "Contextul de sesiune a devenit un stil de răspuns la cerere.")
    if languages:
        adapt_languages(languages, folder, package, result, skills_only)
    if not (native or source.single or source.loose or source.explicit_file):
        adapt_palettes(source, package, folder, result, omit)
    if not (package.skills or package.hooks or package.servers):
        package.note("manual", package.name, "Nu există componente portabile. Nu am generat un plugin gol.")
        return
    copy_support(source, folder, omit, package, budget)
    write_json(folder / ".codex-plugin/plugin.json", result)
    validate(folder, package)
    package.digest = fingerprint(folder)


def validate(folder: Path, package: Package):
    manifest = read_json(folder / ".codex-plugin/plugin.json")
    if manifest.get("name") != package.name:
        raise ConversionError("Numele pluginului nu corespunde manifestului.")
    for key in ("skills","mcpServers","hooks"):
        if key in manifest:
            child(folder, manifest[key])
    for name in package.skills:
        path = child(child(folder, manifest["skills"]), name)
        header, body = split_skill(read_text(path / "SKILL.md", 8 * 1024 * 1024), package, name)
        if not (header.get("name", name) == name and one_line(header.get("description")) and body.strip()):
            raise ConversionError(f"Antet incomplet sau nume invalid în {name}.")
        if (path / "agents/openai.yaml").exists():
            read_yaml(read_text(path / "agents/openai.yaml"))
    if package.servers:
        servers = read_json(folder / ".mcp.json").get("mcpServers", {})
        if sorted(servers) != sorted(package.servers):
            raise ConversionError("Lista de servere MCP nu corespunde manifestului.")
        for name, cfg in servers.items():
            if "command" in cfg:
                start = child(folder, cfg.get("cwd","."))
                for token in [cfg["command"],*cfg.get("args", [])]:
                    if token.startswith("./") and not child(start, token, must_exist=False).exists():
                        package.note("manual", "MCP/" + name, "O cale locală indică o resursă lipsă din pachet.")
    if package.hooks:
        hooks = read_json(folder / "hooks/hooks.json")["hooks"]
        for groups in hooks.values():
            for group in groups:
                for hook in group["hooks"]:
                    for match in re.finditer(r'\$\{PLUGIN_ROOT\}/([\w./-]+)', hook["command"]):
                        if not child(folder, match[1], must_exist=False).exists():
                            package.note("manual", "hooks", f"Resursa {match[1]} lipsește din pachet.")


def choose_output(parent: Path, base: str):
    target = parent / (base + "-codex")
    number = 2
    while target.exists() or target.is_symlink():
        target = parent / f"{base}-codex-{number}"
        number += 1
    return target


def convert(source: str, destination: str | Path, *, name="", verify=True, skills_only=False, progress=lambda s:None):
    if not str(destination).strip():
        raise ConversionError("Alege un folder de destinație.")
    parent = Path(destination).expanduser().resolve()
    progress("Citesc sursa și verific structura…")
    with source_path(str(source)) as input_path:
        if input_path.is_dir() and parent.is_relative_to(input_path):
            raise ConversionError("Alege o destinație în afara folderului sursă.")
        if parent.exists() and not parent.is_dir():
            raise ConversionError("Destinația trebuie să fie un folder.")
        report = Report("import")
        items = discover(input_path, report)
        if any(not item.explicit_file and parent.is_relative_to(item.root) for item in items):
            raise ConversionError("Alege o destinație în afara folderului sursă.")
        if len(items) != 1 and name.strip():
            raise ConversionError("Un nume personalizat se aplică unui singur plugin. Lasă câmpul gol pentru un catalog.")
        base = slug(name.strip() or (items[0].name if len(items) == 1 else input_path.stem), limit=38)
        parent.mkdir(parents=True, exist_ok=True)
        target = choose_output(parent, base)
        used, budget = set(), CopyBudget()
        with tempfile.TemporaryDirectory(prefix=".cc-", dir=parent) as tmp:
            workspace = Path(tmp)
            catalog = workspace / "catalog"
            (catalog / "plugins").mkdir(parents=True)
            index = []
            for pos, item in enumerate(items, 1):
                package = Package(unique_name(slug(name.strip() or item.name), used),
                                  "Codex nativ" if item.native else "Skill" if item.single and item.kind == "skill"
                                  else "Claude → Codex")
                report.packages.append(package)
                progress(f"Adaptez {package.name}  ·  {pos}/{len(items)}")
                folder = workspace / f"pkg-{pos}"
                folder.mkdir()
                try:
                    build(item, package, folder, budget, skills_only)
                except (ConversionError, RecursionError, UnicodeError) as exc:
                    package.note("error", package.name, str(exc) if isinstance(exc, ConversionError) else
                                 "Conținut invalid sau structură prea adâncă.")
                    package.digest = ""
                if package.included:
                    folder.rename(catalog / "plugins" / package.name)
                    index.append({"name":package.name,"source":{"source":"local","path":f"./plugins/{package.name}"},
                                  "policy":{"installation":"AVAILABLE","authentication":"ON_INSTALL"},
                                  "category":"Productivity"})
            key = hashlib.sha256((str(target) + "|" + "|".join(p.digest for p in report.active)).encode()).hexdigest()[:10]
            report.catalog = f"cc-{base}-{key}"
            if index:
                write_json(catalog / INDEX, {"name":report.catalog,"plugins":index})
                if verify:
                    codex_cli.verify(catalog, report, progress)
                else:
                    report.note("review", "Codex CLI", "Verificarea prin Codex a fost dezactivată la cerere.")
            else:
                report.note("error", "Catalog", "Niciun plugin utilizabil. Consultă detaliile din raport.")
            report.digest = fingerprint(catalog, catalog=True)
            report.save(catalog)
            if target.exists() or target.is_symlink():
                raise ConversionError("Destinația a fost creată între timp. Repetă conversia.")
            catalog.rename(target)
    progress("Raportul este gata.")
    return target, report
