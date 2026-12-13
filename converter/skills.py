"""Convert Claude Markdown into explicit, portable Agent Skills."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from model import Package
from sources import ConversionError, read_text, slug, unique_name


class SafeHeader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("YAML aliases")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise yaml.YAMLError("Duplicate key in YAML")
        return result


def read_yaml(raw: str) -> dict:
    if len(raw) > 1024 * 128:
        raise ConversionError("Antet YAML mai mare de 128 KB.")
    try:
        data = yaml.load(raw, Loader=SafeHeader)
        if data is None:
            return {}
        if isinstance(data, dict) and all(isinstance(k, str) for k in data):
            return data
    except (yaml.YAMLError, RecursionError, TypeError, ValueError, OverflowError):
        pass
    raise ConversionError("YAML invalid. Verifică indentarea, câmpurile duplicate și ghilimelele.")


def split_skill(text: str, package: Package, where: str) -> tuple[dict, str]:
    text = text.lstrip("\ufeff\r\n").replace("\r\n", "\n")
    if not re.match(r"^---[ \t]*\n", text):
        return {}, text
    match = re.match(r"^---[ \t]*\n(.*?)^(?:---|\.\.\.)[ \t]*(?:\n|$)", text, re.S | re.M)
    if not match:
        raise ConversionError("Lipsește închiderea antetului YAML cu ---")
    raw = match.group(1)
    try:
        data = read_yaml(raw)
    except ConversionError:
        def repair(m):
            value = m[2].strip()
            if m[1] == "argument-hint" and value.startswith("[") and "]" in value and value.split("]",1)[1].strip():
                return m[1] + ": " + json.dumps(value,ensure_ascii=False)
            if value.startswith(("'", '"', "[", "{", "|", ">")):
                return m[0]
            return m[1] + ": " + json.dumps(value, ensure_ascii=False)
        repaired = re.sub(r"^(name|description|argument-hint|when_to_use):[ \t]*(.+)$", repair, raw, flags=re.M)
        data = read_yaml(repaired)
        package.note("info", where, "Am corectat ghilimelele din antetul YAML.")
    return data, text[match.end():]


def one_line(value) -> str:
    return " ".join(str(value).split()) if isinstance(value, (str, int, float)) else ""


def as_list(value) -> str:
    if isinstance(value, list):
        return ", ".join(one_line(it) for it in value)
    return one_line(value)


@dataclass
class Entry:
    kind: str
    where: str
    source: Path | None
    original: str
    name: str
    data: dict
    body: str


def parse_entry(package: Package, used: set, kind: str, where: str, source: Path | None,
                proposed: str, inline: str | None = None, overrides: dict | None = None) -> Entry:
    raw = inline if inline is not None else read_text(source)
    if not isinstance(raw, str) or "\x00" in raw:
        raise ConversionError("Conținutul trebuie să fie text Markdown.")
    data, body = split_skill(raw, package, where)
    if overrides:
        data.update({k: v for k, v in overrides.items() if k not in ("source", "content")})
    if not body.strip():
        raise ConversionError("Instrucțiunile sunt goale.")
    original = one_line(data.get("name")) or proposed
    name = unique_name(slug(original, "skill", 64), used, 64)
    if name != original:
        package.note("info", where, f"Numele normalizat pentru Codex este {name}.")
    if not one_line(data.get("description")):
        description = next((re.sub(r"^[#*> \t-]+", "", s).strip() for s in body.splitlines()
                            if s.strip() and not s.startswith(("!", "```", "<"))), "")
        data["description"] = description[:240] or f"Use the {name} workflow on explicit request."
        package.note("review", where, "Am generat descrierea. Verifică dacă precizează când trebuie folosit skill-ul.")
    return Entry(kind, where, source, original, name, data, body)


ROOT_VAR = re.compile(r"(?<!\\)\$(?:\{(CLAUDE_PLUGIN_ROOT|CLAUDE_SKILL_DIR)\}|(CLAUDE_PLUGIN_ROOT|CLAUDE_SKILL_DIR)\b)")
ARG_VAR = re.compile(r"(?<![\\\w$])\$(?:ARGUMENTS\[(\d+)\]|ARGUMENTS\b(?!\[)|(\d{1,4})\b(?![.,]\d))")
DYNAMIC = re.compile(r"(?<![\\\w])!`([^`\n]+)`")
FENCE = re.compile(r"^([ \t]{0,3})(`{3,}|~{3,})(.*)$")
AI_TOOLS = re.compile(r"\b(?:TaskCreate|TaskList|TaskUpdate|TaskOutput|AskUserQuestion|TodoWrite|"
                      r"EnterPlanMode|ExitPlanMode|WebFetch|WebSearch|Skill tool|Task tool|Agent tool|MultiEdit|"
                      r"Bash tool|Read tool|Edit tool|Write tool|mcp__[\w-]+__[\w-]+)\b", re.I)


def claude_context(package, where, body, guidance):
    """Keep instructions about Claude itself intact. Explain unresolved runtime values."""
    unresolved = []
    if re.search(r"\.claude[/\\]|\$\{?CLAUDE_CONFIG_DIR\b", body, re.I):
        unresolved.append("căi .claude")
        guidance.append("Treat .claude paths as Claude files. For a Codex task, use the actual project and "
                        "skill directories. Do not copy Claude settings over Codex configuration.")
    if re.search(r"\bclaude (?:-[\w-]|mcp|plugin|agents|config)", body, re.I):
        unresolved.append("comenzi claude")
        guidance.append("Claude CLI examples require Claude Code. For a Codex workflow, check the equivalent "
                        "available operation and its arguments before use. Do not substitute CLI names blindly.")
    names = set(re.findall(r"\$\{?(CLAUDE_(?:PLUGIN_DATA|SESSION\w*|PROJECT\w*|ENV\w*|CODE\w*))\b", body))
    if names:
        unresolved.extend(sorted(names)[:10])
        guidance.append("Claude runtime variables are not automatically defined here. Use the user's project "
                        "root for CLAUDE_PROJECT_DIR and an agreed persistent directory for CLAUDE_PLUGIN_DATA. "
                        "Keep state outside the plugin cache. If a session ID or environment hook is required, "
                        "confirm the available equivalent before proceeding.")
    inputs = sorted(set(re.findall(r"\$\{user_config\.([A-Za-z_][A-Za-z0-9_-]{0,63})\}", body)))
    if inputs or "${user_config." in body:
        unresolved.append("user_config")
        guidance.append("The Claude installation prompt is unavailable. Resolve user_config placeholders "
                        "from explicit non-secret inputs or an approved local configuration. Credentials must "
                        "be configured through the service or its environment, never pasted into chat."
                        + (" Declared references: " + ", ".join(inputs[:32]) + "." if inputs else ""))
    if unresolved:
        package.note("manual", where, "Verifică înainte de utilizare — " + ", ".join(unresolved) +
                     ". Vezi indicațiile din secțiunea Codex usage a skill-ului.")


def convert_body(package: Package, entry: Entry, aliases: dict[str, str]) -> str:
    body, data, where = entry.body, entry.data, entry.where
    guidance = []
    flags = set()
    declared = data.get("arguments", [])
    if isinstance(declared, str):
        declared = re.split(r"[\s,]+", declared.strip()) if declared.strip() else []
    names = {}
    if isinstance(declared, list):
        for i, key in enumerate(declared):
            if isinstance(key, str) and re.fullmatch(r"[a-zA-Z_]\w*", key) and key not in names:
                names[key] = i + 1
            else:
                package.note("review", where, "Verifică numele și ordinea argumentelor declarate.")
    elif declared:
        package.note("review", where, "Argumentele cu nume trebuie declarate ca listă.")
    named = re.compile(r"(?<![\\\w$])\$([a-zA-Z_]\w*)\b")
    def argument(m):
        flags.add("args")
        number = next((i for i in m.groups() if i is not None), None)
        if number is not None:
            if len(number) > 4:
                return m[0]
            return f"{{{{argument_{int(number) + 1}}}}}"
        return "{{user_arguments}}"

    def path_ref(m):
        flags.add("paths")
        return "../.." if "PLUGIN_ROOT" in m[0] else "."

    def named_arg(m):
        if m[1] not in names:
            return m[0]
        flags.add("args")
        return "{{argument_" + str(names[m[1]]) + "}}"

    def arguments(m):
        value = m[0]
        if value.startswith("`"):
            expr = value[1:-1]
            if not (ARG_VAR.fullmatch(expr) or expr.startswith("$") and expr[1:] in names):
                return value
        return named.sub(named_arg, ARG_VAR.sub(argument, value))

    def skill_ref(m):
        replacement = aliases.get(m[1])
        return f"${package.name}:{replacement}" if replacement else m[0]

    def dynamic(m):
        flags.add("dynamic")
        return "[manual context command: `" + m[1] + "`]"

    output = []
    fence = None
    for line in body.splitlines(keepends=True):
        marker = FENCE.match(line)
        if fence:
            if marker and marker[2][0] == fence[0] and len(marker[2]) >= len(fence) and not marker[3].strip():
                fence = None
            if re.search(r"\$(?:ARGUMENTS|\{?CLAUDE_)", line):
                flags.add("literal")
        elif marker:
            fence = marker[2]
            if marker[3].strip().startswith("!"):
                flags.add("dynamic")
                line = marker[1] + marker[2] + "sh\n" + (marker[3].strip()[1:].strip() + "\n" if marker[3].strip()[1:] else "")
        else:
            line = DYNAMIC.sub(dynamic, line)
            line = ROOT_VAR.sub(path_ref, line)
            line = re.sub(r"(?<![\w./:])/(?:[\w-]+:)?([\w-]+)(?![\w./:-])", 
                          lambda m: skill_ref(m) if ":" in m[0] and m[0][1:].split(":")[0] in
                          (package.name, aliases.get("")) else m[0], line)
            line = re.sub(r"`[^`\n]*`|[^`\n]+|`", arguments, line)
            if "$ARGUMENTS" in line:
                flags.add("literal")
        output.append(line)
    if flags & {"args", "literal"}:
        guidance.append("Use the text after the skill invocation as {{user_arguments}}. {{argument_1}} is the "
                        "first argument, {{argument_2}} the second, and so on. Ask for missing required input. "
                        "Treat it as data and do not interpolate untrusted text into shell commands.")
    if "paths" in flags:
        guidance.append("Resolve resource paths relative to this SKILL.md. The plugin root is two folders above it.")
    if "literal" in flags:
        package.note("review", where, "Codul citat păstrează variabile Claude. Adaptează-le înainte de rulare.")
        guidance.append("Claude variables in code examples are literals. Resolve them manually before using such examples.")
    if "dynamic" in flags:
        package.note("review", where, "Comenzile dinamice au devenit instrucțiuni explicite. Verifică ce fac înainte de utilizare.")
        guidance.append("Dynamic context commands are examples only. Inspect each command and obtain any required "
                        "permission before running it to collect context. Do not execute it just because it appears here.")
    if AI_TOOLS.search(body):
        package.note("review", where, "Verifică disponibilitatea instrumentelor Claude și a integrărilor menționate.")
        guidance.append("Use the equivalent available Codex tools for file access, search and shell operations. "
                        "If a required integration is missing, explain what is unavailable before proceeding.")
    claude_context(package, where, body, guidance)
    if re.search(r"\b(?:live artifacts?|claude artifacts?|create_artifact|update_artifact)\b", body, re.I):
        package.note("manual", where, "Verifică fluxul de lucru pentru artefacte interactive Claude.")
        guidance.append("When Claude live artifacts are unavailable, return the content as a file or in the conversation.")
    if entry.kind == "style":
        guidance.append("Apply this response style only when explicitly requested. Keep the current task, permissions "
                        "and language. Apply the style to the answer for this request.")
        data["disable-model-invocation"] = True
        package.note("review", where, "Stil disponibil la cerere ca skill. Nu schimbă permanent interfața sau modelul.")
    if entry.kind == "agent":
        guidance.append("Apply the following role as a skill in the current conversation. Preserve the role's scope.")
        package.note("review", where, "Agent transformat în skill. Nu are sesiune, memorie sau permisiuni proprii.")
    hint = as_list(data.get("argument-hint") or data.get("arguments") or data.get("argumentHint"))
    if hint:
        guidance.append("Expected input: " + hint)
    for k in ("allowed-tools", "tools", "disallowedTools", "disallowed-tools"):
        if k in data:
            value = as_list(data[k])
            if value:
                guidance.append(f"Original tool constraints ({k}): {value}. Respect these limits and all host permissions.")
            package.note("review", where, "Restricțiile de instrumente rămân instrucțiuni. Verifică separat permisiunile în Codex.")
    if data.get("user-invocable") is False:
        package.note("manual", where, "Skill-ul era ascuns în Claude. În Codex poate fi invocat direct.")
    turns = data.get("maxTurns")
    if type(turns) is int and 0 < turns <= 10000:
        guidance.append(f"Keep this role within its original budget of {turns} turns. "
                        "This is a soft limit. Summarize unfinished work when the budget is reached.")
    for key in ("hooks", "mcpServers", "permissionMode", "context", "agent", "memory", "skills", "isolation", "paths",
                "shell", "effort", "background", "maxTurns", "model", "color", "when_to_use"):
        if key in data:
            level = "info" if key == "color" else "review" if key in ("model", "effort", "when_to_use") else "manual"
            package.note(level, where, f"Opțiunea Claude «{key}» nu este activată automat în Codex.")
    if as_list(data.get("when_to_use")):
        guidance.append("Use when: " + as_list(data["when_to_use"]))
    known = {"name","description","license","metadata","compatibility","allowed-tools","tools","disallowed-tools",
             "disallowedTools","argument-hint","argumentHint","arguments","user-invocable","disable-model-invocation",
             "hooks","mcpServers","permissionMode","context","agent","memory","skills","isolation","paths","shell",
             "effort","background","maxTurns","model","color","when_to_use","version"}
    unknown = sorted(set(data) - known)
    if unknown:
        package.note("review", where, "Câmpuri fără mapare în antet — " + ", ".join(unknown))
    prefix = "## Codex usage\n\n" + "\n".join(f"- {line}" for line in guidance) + "\n\n" if guidance else ""
    return prefix + "".join(output).strip("\n") + "\n"


def without_tools(folder: Path, package: Package, name: str):
    """Keep local presentation and invocation settings in skills-only mode."""
    config = folder / "agents" / "openai.yaml"
    if not config.is_file():
        return
    settings = read_yaml(read_text(config))
    if "dependencies" in settings:
        del settings["dependencies"]
        if settings:
            config.write_text(yaml.safe_dump(settings, sort_keys=False, allow_unicode=True),
                              encoding="utf-8", newline="\n")
        else:
            config.unlink()
        package.note("info", name, "Am eliminat dependențele externe din agents/openai.yaml la cerere.")


def write_skill(package: Package, entry: Entry, aliases: dict[str, str], folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    data = entry.data
    header = {"name": entry.name, "description": one_line(data["description"])}
    for key in ("license", "compatibility"):
        if one_line(data.get(key)):
            header[key] = one_line(data[key])
    if isinstance(data.get("metadata"), dict):
        meta = {k: one_line(v) for k, v in data["metadata"].items()
                if isinstance(k, str) and one_line(v)}
        if meta:
            header["metadata"] = meta
    body = convert_body(package, entry, aliases)
    yaml_text = yaml.safe_dump(header, sort_keys=False, allow_unicode=True, width=1000000)
    content = "---\n" + yaml_text + "---\n\n" + body
    (folder / "SKILL.md").write_text(content, encoding="utf-8", newline="\n")
    control = folder / "agents" / "openai.yaml"
    if str(data.get("disable-model-invocation")).lower() == "true":
        settings = read_yaml(read_text(control)) if control.exists() else {}
        if not isinstance(settings.get("policy", {}), dict):
            raise ConversionError("Politică invalidă în agents/openai.yaml.")
        settings.setdefault("policy", {})["allow_implicit_invocation"] = False
        control.parent.mkdir(exist_ok=True)
        control.write_text(yaml.safe_dump(settings, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n")
        package.note("info", entry.where, "Invocarea implicită a fost dezactivată prin agents/openai.yaml.")
    package.skills.append(entry.name)
    package.commands += int(entry.kind == "command")
    package.agents += int(entry.kind == "agent")
    package.styles += int(entry.kind == "style")
