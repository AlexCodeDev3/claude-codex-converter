"""Translate supported hooks and MCP servers. Never spawn the referenced commands."""
from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from pathlib import Path

from model import Package
from sources import ConversionError, child, read_json, read_text, slug, write_json

EVENTS = {"SessionStart", "SessionEnd", "UserPromptSubmit", "Stop", "Interrupt", "PreToolUse",
          "PostToolUse", "PermissionRequest", "PreCompact", "PostCompact", "SubagentStart",
          "SubagentStop", "PreModelRequest", "PostModelRequest"}
ENV = re.compile(r"\$\{([a-zA-Z_]\w*)\}|\$([a-zA-Z_]\w*)")
SECRET = re.compile(r"token|authorization|cookie|secret|password|passwd|api[-_]?key|credential|private[-_]?key", re.I)
FIXED = re.compile(r"(?:\bBearer\s+[a-z0-9._-]{8,}|(?:api[_-]?key|token|password|secret)[=: ]+[\"']?[\w./+-]{6,}|"
                   r"\b(?:sk-[a-zA-Z0-9_-]{20,}|gh[pousr]_[a-zA-Z0-9]{20,}|glpat-[a-zA-Z0-9_-]{16,}))", re.I)
CLAUDE_ROOT = re.compile(r"\$(?:\{CLAUDE_PLUGIN_ROOT\}|CLAUDE_PLUGIN_ROOT\b)")
CLAUDE_DATA = re.compile(r"\$(?:\{CLAUDE_PLUGIN_DATA\}|CLAUDE_PLUGIN_DATA\b)")
HOOK_VARS = re.compile(r"\$(?:env:|\{)?(?:user_config|CLAUDE_(?:PROJECT_DIR|ENV_FILE|SESSION_ID|CONFIG_DIR|SKILL_DIR|CODE\w*))",re.I)


def configurations(root: Path, manifest: dict, key: str, default: str, omit: set,
                   package: Package, native=False, restricted=False, skills_only=False):
    items = manifest.get(key, [])
    items = list(items) if isinstance(items, list) else [items]
    default_path = child(root, default, must_exist=False)
    if default_path.is_file():
        omit.add(default_path)
        if not (native and key in manifest or restricted):
            items.insert(0, default)
    seen = set()
    for item in items:
        if isinstance(item, str):
            path = child(root, item, must_exist=False)
            omit.add(path)
            if path in seen:
                continue
            seen.add(path)
        if skills_only:
            package.note("info", key, "Integrare omisă la cerere prin opțiunea Doar skill-uri.")
            continue
        if isinstance(item, str):
            try:
                data = read_json(path)
            except ConversionError as exc:
                package.note("manual", key, str(exc))
                continue
        elif isinstance(item, dict):
            data = item
        else:
            package.note("manual", key, "Declarație invalidă. Selectează un fișier JSON sau un obiect.")
            continue
        data = data.get(key, data)
        if isinstance(data, dict):
            yield data
        else:
            package.note("manual", key, "Configurația trebuie să fie un obiect JSON.")


def windows_hook(command):
    """Only translate the common simple invocation. Do not reinterpret a shell program."""
    if not re.fullmatch(r'(?:python3?|node|pwsh|powershell|bun|deno)\s+["\w./:{}$\s=-]+', command):
        return None
    if "$" in CLAUDE_ROOT.sub("", command) or command.count('"') % 2:
        return None
    translated = CLAUDE_ROOT.sub("$env:PLUGIN_ROOT", command)
    translated = re.sub(r"^python3\b", "python", translated)
    if "$env:PLUGIN_ROOT" in translated:
        translated = re.sub(r'(?<!")(\$env:PLUGIN_ROOT/[^\s"]+)', r'"\1"', translated)
    return translated


def session_text(command, root):
    """Recognize a literal, non-interpolated here document. Never interpret Bash."""
    invocation = re.fullmatch(r'(?:bash|sh) "\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+\.sh)"', command)
    if not invocation or not root:
        return None
    try:
        path = child(root, invocation[1])
        lines = read_text(path, 96 * 1024).splitlines()
        start = next(i for i, line in enumerate(lines) if line.strip() and not line.startswith("#"))
        if not re.fullmatch(r"\s*cat\s+<<\s*'EOF'\s*", lines[start]):
            return None
        end = lines.index("EOF", start+1)
        if "\n".join(lines[end+1:]).strip() not in ("", "exit 0"):
            return None
        data = json.loads("\n".join(lines[start+1:end]))
        if not isinstance(data, dict) or set(data) != {"hookSpecificOutput"}:
            return None
        output = data["hookSpecificOutput"]
        if (not isinstance(output, dict) or set(output) != {"hookEventName", "additionalContext"}
                or output["hookEventName"] != "SessionStart"):
            return None
        text = output["additionalContext"]
        if (isinstance(text, str) and text.strip() and len(text) <= 32000 and not FIXED.search(text)
                and "\0" not in text):
            text.encode("utf-8")
            return text
    except (ConversionError, OSError, StopIteration, ValueError, RecursionError):
        pass
    return None


def portable_context(dest, text):
    data = json.dumps({"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":text}},
                      ensure_ascii=True)
    name = "hooks/context-" + hashlib.sha256(data.encode("ascii")).hexdigest()[:16] + ".json"
    (dest/"hooks").mkdir(exist_ok=True)
    (dest/name).write_text(data + "\n", encoding="ascii", newline="\n")
    return {"command":'cat "${PLUGIN_ROOT}/' + name + '"',
            "commandWindows":"[Console]::Write([IO.File]::ReadAllText((Join-Path $env:PLUGIN_ROOT '" + name + "')))"}


def convert_hooks(configs, dest: Path, package: Package, native=False, root=None, styles_only=None):
    out = {}
    seen = set()
    for config in configs:
        if styles_only is not None:
            package.note("info", "hooks", "Hook-uri omise la cerere prin opțiunea Doar skill-uri.")
            if not native and isinstance(config.get("SessionStart"), list):
                for group in config["SessionStart"]:
                    if not isinstance(group, dict) or set(group) - {"hooks","description"}:
                        continue
                    for action in group.get("hooks", []) if isinstance(group.get("hooks"), list) else []:
                        if (isinstance(action, dict) and action.get("type") == "command" and
                                not set(action) - {"type","command","timeout","description","statusMessage"} and
                                isinstance(action.get("command"), str)):
                            text = session_text(action["command"], root)
                            if text and text not in styles_only:
                                styles_only.append(text)
            continue
        for event, groups in config.items():
            label = f"hooks/{event}"
            if event not in EVENTS or not isinstance(groups, list):
                package.note("manual", label, "Eveniment nesuportat sau format invalid. Nu a fost activat.")
                continue
            for group in groups:
                if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                    package.note("manual", label, "Grup de hook-uri invalid.")
                    continue
                new = {}
                if set(group) - {"hooks", "matcher", "description"}:
                    package.note("manual", label, "Grup omis pentru a păstra condițiile de execuție necunoscute.")
                    continue
                if "matcher" in group:
                    matcher = group["matcher"]
                    if not isinstance(matcher, str):
                        package.note("manual", label, "Filtru de eveniment invalid. Grup omis.")
                        continue
                    if matcher not in ("", "*", ".*"):
                        new["matcher"] = matcher
                        package.note("review", label, "Verifică filtrul de eveniment cu numele instrumentelor Codex.")
                commands = []
                for action in group["hooks"]:
                    if not isinstance(action, dict) or action.get("type") != "command":
                        package.note("manual", label, "Sunt portate numai acțiunile de tip command.")
                        continue
                    cmd = action.get("command")
                    if not isinstance(cmd, str) or not cmd.strip():
                        package.note("manual", label, "Comanda goală a fost omisă.")
                        continue
                    if FIXED.search(json.dumps(action)):
                        package.note("manual", label, "Posibil secret în comanda hook-ului. Mută-l într-o variabilă de mediu.")
                        continue
                    extras = set(action) - {"type","command","commandWindows","timeout","statusMessage","description"}
                    if extras:
                        names = sorted(k for k in extras if re.fullmatch(r"[a-zA-Z][\w-]{0,40}", k))
                        suffix = " — " + ", ".join(names[:12]) if names else ""
                        package.note("manual", label, "Comandă omisă pentru a păstra condițiile de execuție. "
                                     "Opțiuni fără echivalent sigur" + suffix + ".")
                        continue
                    if (not all(isinstance(action[k], str) for k in ("commandWindows", "statusMessage") if k in action)
                            or any(HOOK_VARS.search(v) for v in (cmd,action.get("commandWindows","")))):
                        package.note("manual", label, "Comandă omisă. Verifică textul și variabilele specifice Claude.")
                        continue
                    if "timeout" in action and (type(action["timeout"]) is not int or action["timeout"] <= 0):
                        package.note("manual", label, "Timeout invalid. Acțiune omisă.")
                        continue
                    mapped = {k:v for k,v in action.items() if k != "description"}
                    if not native:
                        mapped["command"] = CLAUDE_DATA.sub("${PLUGIN_DATA}", CLAUDE_ROOT.sub("${PLUGIN_ROOT}", cmd))
                        if mapped.get("commandWindows"):
                            win_cmd = re.sub(r"\$env:CLAUDE_PLUGIN_(ROOT|DATA)\b",
                                             lambda m:"$env:PLUGIN_"+m[1].upper(),mapped["commandWindows"],flags=re.I)
                            mapped["commandWindows"] = CLAUDE_DATA.sub("$env:PLUGIN_DATA",
                                CLAUDE_ROOT.sub("$env:PLUGIN_ROOT",win_cmd))
                        if not mapped.get("commandWindows"):
                            text = session_text(cmd, root) if event == "SessionStart" else None
                            win = windows_hook(cmd)
                            if text:
                                mapped.update(portable_context(dest, text))
                                package.note("info", label, "Context static pentru Windows și Unix. Nu necesită Bash.")
                            elif win:
                                mapped["commandWindows"] = win
                            elif re.search(r"\$|^(/|bash |sh |zsh )|\.sh\b|&&|\|\|", cmd):
                                package.note("manual", label, "Comanda vizează un shell Unix. Adaugă commandWindows pentru PowerShell.")
                    fingerprint = (event, new.get("matcher"), json.dumps(mapped, sort_keys=True))
                    if fingerprint in seen:
                        continue
                    seen.add(fingerprint)
                    commands.append(mapped)
                    package.hooks.append(event)
                if commands:
                    new["hooks"] = commands
                    out.setdefault(event, []).append(new)
    if out:
        package.note("review", "hooks", "Verifică scripturile, datele de intrare și ieșire și aprobă doar hook-uri de încredere în Codex.")
        write_json(dest / "hooks/hooks.json", {"hooks": out})
    return bool(out)


def require_env(package: Package, name: str):
    if name not in package.required_env:
        package.required_env.append(name)
    return name


def variable(value: str):
    match = ENV.fullmatch(value)
    return (match[1] or match[2]) if match else None


def as_map(value):
    if not isinstance(value, dict) or any(not isinstance(v, str) for v in value.values()):
        raise ConversionError("Cheile și valorile din env sau headers trebuie să fie texte.")
    return value


def http_config(config, package, name):
    url = config.get("url")
    parsed = urllib.parse.urlsplit(url) if isinstance(url, str) else None
    if (not parsed or parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username
            or parsed.password or "$" in url or FIXED.search(url) or any(
                SECRET.search(key) for key, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))):
        raise ConversionError("URL invalid, dinamic sau cu posibile credențiale. Configurează manual endpointul.")
    mapped = {"url": url}
    if parsed.scheme != "https" and parsed.hostname not in ("127.0.0.1", "::1", "localhost"):
        package.note("review", name, "Endpoint HTTP fără TLS. Verifică destinația înainte de utilizare.")
    for key, value in as_map(config.get("headers", {})).items():
        auth = key.lower() == "authorization"
        bearer = re.fullmatch(r"Bearer\s+(.+)", value, re.I) if auth else None
        var = variable(bearer[1] if bearer else value)
        if not var and (SECRET.search(key) or FIXED.search(value) or "$" in value):
            var = slug(f"{name}-{key}", "mcp-secret").upper().replace("-", "_")
            if var[0].isdigit():
                var = "MCP_" + var
            package.note("manual", name, f"Am eliminat valoarea sensibilă sau dinamică. Configurează {var} în mediu.")
        if var:
            require_env(package, var)
            if bearer:
                mapped["bearer_token_env_var"] = var
            else:
                mapped.setdefault("env_http_headers", {})[key] = var
        else:
            mapped.setdefault("http_headers", {})[key] = value
    return mapped


def stdio_config(config, package, name, root):
    cmd = config.get("command")
    args = config.get("args", [])
    if not isinstance(cmd, str) or not cmd.strip() or not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise ConversionError("Comandă sau argumente stdio invalide.")
    cwd = config.get("cwd", ".")
    if not isinstance(cwd, str):
        raise ConversionError("Director MCP invalid.")
    start = child(root, CLAUDE_ROOT.sub(".", cwd))
    if not start.is_dir():
        raise ConversionError("Directorul de pornire lipsește.")
    values = [cmd, *args]
    if FIXED.search(" ".join(values)):
        raise ConversionError("Posibil secret în argumentele MCP. Mută-l în mediu.")
    if any(CLAUDE_ROOT.search(v) for v in values) and start != root:
        raise ConversionError("Căile PLUGIN_ROOT necesită directorul de pornire la rădăcina pluginului.")
    remapped = [CLAUDE_ROOT.sub(".", v) for v in values]
    container_env = []
    if cmd.lower() in ("docker","docker.exe") and args[:1] == ["run"]:
        # Docker accepts "-e NAME" to forward NAME from its own environment.
        for i in range(3,len(remapped)):
            if remapped[i-1] in ("-e","--env"):
                key, sep, value = remapped[i].partition("=")
                if re.fullmatch(r"[a-zA-Z_]\w*", key) and (not sep or variable(value) == key):
                    remapped[i] = key
                    if key not in container_env:
                        container_env.append(key)
        package.note("review", name, "Verifică imaginea, volumele și permisiunile Docker înainte de pornire.")
    if any(re.search(r"\$\{|\$[A-Za-z_]", v) for v in remapped):
        raise ConversionError("Argumentele dinamice stdio necesită configurare manuală.")
    out = {"command": remapped[0], "args": remapped[1:], "cwd": start.relative_to(root).as_posix()}
    if container_env:
        out["env_vars"] = [require_env(package, k) for k in container_env]
    for key, value in as_map(config.get("env", {})).items():
        if not re.fullmatch(r"[a-zA-Z_]\w*", key):
            raise ConversionError("Nume de variabilă de mediu invalid.")
        var = variable(value)
        if var or "$" in value or SECRET.search(key) or FIXED.search(value):
            if var != key:
                package.note("manual", name, f"Setează variabila {key} în sistem. Nu am copiat valoarea din sursă.")
            if key not in out.get("env_vars", []):
                out.setdefault("env_vars", []).append(require_env(package, key))
        else:
            out.setdefault("env", {})[key] = value
    if cmd.lower() in ("npx", "npm", "uvx", "bunx", "pipx"):
        package.note("review", name, "Lansatorul poate descărca pachete la prima rulare. Verifică versiunile.")
    return out


def convert_mcp(configs, dest, package, root, native=False):
    out = {}
    for config in configs:
        for name, spec in config.items():
            try:
                if not re.fullmatch(r"[\w.-]+", name) or not isinstance(spec, dict):
                    raise ConversionError("Nume sau configurație de server invalidă.")
                if name in out:
                    raise ConversionError("Nume de server repetat. A fost păstrată prima definiție.")
                transport = spec.get("type", "http" if "url" in spec else "stdio")
                if transport in ("http", "streamable-http", "streamable_http"):
                    allowed = {"type","url","headers","description","disabled","enabled"}
                    if "command" in spec:
                        raise ConversionError("Serverul combină două transporturi.")
                    server = http_config(spec, package, name)
                elif transport == "stdio":
                    allowed = {"type","command","args","env","cwd","description","disabled","enabled"}
                    server = stdio_config(spec, package, name, root)
                else:
                    raise ConversionError("Transport MCP neacceptat. Alege stdio sau Streamable HTTP.")
                if native:
                    for k in ("enabled_tools","disabled_tools","tool_timeout_sec","startup_timeout_sec","env_vars",
                              "http_headers","env_http_headers","bearer_token_env_var","scopes","required","oauth_resource"):
                        if k in spec:
                            if k == "http_headers" and any(SECRET.search(h) or FIXED.search(v) for h,v in as_map(spec[k]).items()):
                                raise ConversionError("Antet nativ cu posibile date secrete. Folosește o variabilă de mediu.")
                            allowed.add(k)
                            server[k] = spec[k]
                if set(spec) - allowed:
                    raise ConversionError("Câmpuri fără mapare sigură — " + ", ".join(sorted(set(spec) - allowed)))
                if spec.get("disabled") or spec.get("enabled") is False:
                    server["enabled"] = False
                out[name] = server
                package.servers.append(name)
            except (ConversionError, ValueError) as err:
                package.note("manual", "MCP/" + name, str(err) if isinstance(err, ConversionError) else "URL invalid.")
    if out:
        package.note("review", "MCP", "Verifică dependențele, accesul și autentificarea serverelor înainte de conectare.")
        write_json(dest / ".mcp.json", {"mcpServers": out})
    return bool(out)
