"""Read local Claude packages and public Git archives without running their code."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

MIB = 1024 * 1024
MAX_FILES = 18000
MAX_TOTAL = 450 * MIB
MAX_SINGLE = 96 * MIB
SKIP_DIRS = {
    ".git", ".svn", ".hg", ".idea", ".vscode", ".cache", "__pycache__", "node_modules",
    ".venv", "venv", ".pytest_cache", ".ruff_cache", ".mypy_cache", "__macosx", ".tox",
}
PRIVATE_FILES = {
    ".npmrc", ".pypirc", ".netrc", ".git-credentials", "credentials.json", ".credentials.json",
    "auth.json", "id_rsa", "id_ed25519", "id_ecdsa", ".claude.json", "settings.local.json",
}
RESERVED = re.compile(r"^(con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])(?:\..*)?$", re.I)


class ConversionError(Exception):
    """An actionable error suitable for the user interface."""


def is_private(path: Path) -> bool:
    key = path.name.lower()
    return (key in PRIVATE_FILES or key.endswith((".key", ".p12", ".pfx", ".pem"))
            or (key == ".env" or key.startswith(".env."))
            and key not in {".env.example", ".env.template", ".env.sample"})


def slug(value: str, fallback: str = "import-codex", limit: int = 56) -> str:
    raw = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode().lower()
    name = re.sub("[^a-z0-9]+", "-", raw).strip("-") or fallback
    if RESERVED.match(name):
        name = "import-" + name
    return name[:limit].rstrip("-")


def unique_name(name: str, used: set[str], limit: int = 56) -> str:
    result = name
    count = 2
    while result in used:
        suffix = f"-{count}"
        result = name[:limit - len(suffix)].rstrip("-") + suffix
        count += 1
    used.add(result)
    return result


def linked(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def safe_parts(value: str) -> list[str]:
    path = value.replace("\\", "/")
    if path.startswith("/") or re.search(r'[<>:"|?*\x00-\x1f]', path):
        raise ConversionError("Cale absolută sau caractere nepermise în pachet.")
    parts = [part for part in path.split("/") if part not in {"", "."}]
    if len(parts) > 60 or any(
        p == ".." or p.endswith((" ", ".")) or RESERVED.match(p) or len(p) > 245 for p in parts
    ):
        raise ConversionError("Pachetul conține o cale nepermisă sau prea lungă.")
    return parts


def child(root: Path, value: str, *, must_exist: bool = True) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ConversionError("Calea declarată în manifest este invalidă.")
    path = root
    for part in safe_parts(value):
        path = path / part
        if path.is_symlink() or (path.exists() and linked(path)):
            raise ConversionError(f"Legătură externă neacceptată în {value}.")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ConversionError("Calea depășește directorul pachetului.")
    if must_exist and not path.exists():
        raise ConversionError(f"Lipsește calea declarată {value}.")
    return path


def read_text(path: Path, limit: int = 4 * MIB) -> str:
    if not path.is_file() or linked(path) or path.stat().st_size > limit:
        raise ConversionError(f"Fișier lipsă, legat sau prea mare — {path.name}.")
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeError as exc:
        raise ConversionError(f"{path.name} trebuie salvat în UTF-8.") from exc


def read_json(path: Path) -> dict:
    try:
        value = json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise ConversionError(f"JSON invalid în {path.name}, la linia {exc.lineno}.") from exc
    if not isinstance(value, dict):
        raise ConversionError(f"{path.name} trebuie să conțină un obiect JSON.")
    return value


def write_json(path: Path, value: object):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def extract(archive: Path, target: Path, subsection: str = "") -> Path:
    selected = safe_parts(subsection)
    total = 0
    paths = set()
    try:
        with zipfile.ZipFile(archive) as package:
            entries = package.infolist()
            if len(entries) > MAX_FILES * 3:
                raise ConversionError("Prea multe fișiere în ZIP. Alege un singur plugin.")
            for entry in entries:
                raw = entry.filename.replace("\\", "/")
                if selected:
                    # GitHub and GitLab place the repository under a wrapper folder.
                    tail = list(PurePosixPath(raw).parts)[1:]
                    if tail[:len(selected)] != selected:
                        continue
                parts = safe_parts(raw)
                if not parts or entry.is_dir() or any(p.lower() in SKIP_DIRS for p in parts):
                    continue
                mode = entry.external_attr >> 16
                if stat.S_ISLNK(mode) or entry.flag_bits & 1:
                    raise ConversionError("ZIP cu legături simbolice sau fișiere criptate. Folosește un folder obișnuit.")
                if selected:
                    parts = parts[len(selected):]
                key = "/".join(parts).casefold()
                if not parts or key in paths:
                    raise ConversionError("Arhiva conține nume de fișiere care se suprapun pe Windows.")
                paths.add(key)
                total += entry.file_size
                if entry.file_size > MAX_SINGLE or total > MAX_TOTAL or len(paths) > MAX_FILES:
                    raise ConversionError("Arhivă prea mare. Selectează un folder mai mic.")
                out = target.joinpath(*parts)
                out.parent.mkdir(parents=True, exist_ok=True)
                with package.open(entry) as src, out.open("xb") as dst:
                    shutil.copyfileobj(src, dst, length=128 * 1024)
                if mode & 0o111 and os.name != "nt":
                    out.chmod(0o755)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, FileExistsError, NotADirectoryError) as exc:
        raise ConversionError("Arhiva ZIP este incompletă, criptată sau invalidă.") from exc
    if not paths:
        raise ConversionError("Nu am găsit fișiere în folderul sau arhiva aleasă.")
    children = list(target.iterdir())
    if len(children) == 1 and children[0].is_file() and children[0].suffix.lower() == ".md":
        return children[0]
    if len(children) == 1 and children[0].is_dir() and children[0].name not in {
        "skills", ".claude-plugin", ".codex-plugin", "agents", "commands", "hooks", ".claude"
    }:
        return children[0]
    return target


def remote_archive(address: str) -> tuple[str, str, str]:
    url = urllib.parse.urlsplit(address)
    if url.scheme != "https" or url.netloc.lower() not in ("github.com", "raw.githubusercontent.com", "gitlab.com"):
        raise ConversionError("Folosește un link HTTPS public de pe github.com sau gitlab.com.")
    path = urllib.parse.unquote(url.path).strip("/")
    parts = safe_parts(path)
    if len(parts) < 2:
        raise ConversionError("Linkul trebuie să indice un proiect sau un folder din proiect.")
    subfolder = ""
    ref = "HEAD"
    github = url.hostname in ("github.com", "raw.githubusercontent.com")
    if github:
        project = parts[:2]
        if url.hostname == "raw.githubusercontent.com":
            parts.insert(2, "raw")
        if len(parts) > 2:
            if len(parts) < 4 or parts[2] not in ("tree", "blob", "raw", "archive"):
                raise ConversionError("Copiază adresa proiectului sau a folderului GitHub din browser.")
            if parts[2] == "archive":
                if not parts[-1].endswith(".zip") or (len(parts) != 4 and
                        not (len(parts) >= 6 and parts[3:5] in (["refs","heads"], ["refs","tags"]))):
                    raise ConversionError("Copiază linkul către o arhivă ZIP publică de pe GitHub.")
                ref = "/".join(parts[3:])[:-4]
                safe_parts(ref)
                if not ref or ref.endswith("/") or ref.split("/")[-1] in (".",".."):
                    raise ConversionError("Referința din linkul GitHub este invalidă.")
            else:
                # GitHub's Raw button often spells out refs/heads or refs/tags.
                idx = 5 if parts[3:5] in (["refs","heads"], ["refs","tags"]) else 3
                if len(parts) <= idx or (parts[2] in ("raw","blob") and len(parts) <= idx + 1):
                    raise ConversionError("Linkul GitHub nu indică un fișier sau un folder.")
                ref, subfolder = "/".join(parts[3:idx+1]), "/".join(parts[idx+1:])
    else:
        separator = parts.index("-") if "-" in parts else len(parts)
        project = parts[:separator]
        if separator < len(parts):
            if len(parts) < separator + 3 or parts[separator + 1] not in ("tree", "blob", "raw"):
                raise ConversionError("Copiază adresa proiectului sau a folderului GitLab din browser.")
            if parts[separator+1] != "tree" and len(parts) == separator+3:
                raise ConversionError("Linkul GitLab nu indică un fișier.")
            ref, subfolder = parts[separator + 2], "/".join(parts[separator + 3:])
    if len(project) < 2 or not all(re.fullmatch(r"[a-zA-Z0-9_.-]+", part) for part in project):
        raise ConversionError("Numele proiectului din link este invalid.")
    for ending in ("skill.md", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json",
                   ".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json",
                   "marketplace.json", "plugin.json"):
        if subfolder.lower() == ending or subfolder.lower().endswith("/" + ending):
            subfolder = subfolder[:-len(ending)].rstrip("/")
            break
    project[-1] = project[-1].removesuffix(".git")
    if not project[-1] or project[-1] in (".",".."):
        raise ConversionError("Numele proiectului din link este invalid.")
    key = "/".join(project)
    if github:
        link = f"https://codeload.github.com/{key}/zip/{urllib.parse.quote(ref, safe='/')}"
    else:
        args = {"sha": ref} if ref != "HEAD" else {}
        if subfolder:
            args["path"] = subfolder
        link = f"https://gitlab.com/api/v4/projects/{urllib.parse.quote(key, safe='')}/repository/archive.zip"
        if args:
            link += "?" + urllib.parse.urlencode(args)
    return link, subfolder, project[-1]


def catalog_url(location) -> str:
    """Translate a public GitHub/GitLab catalog reference. Never fetch a secondary repository implicitly."""
    spec = location if isinstance(location, dict) else {"source":"url", "url":location}
    kind = spec.get("source")
    if kind == "github" and isinstance(spec.get("repo"),str):
        url = "https://github.com/" + spec["repo"]
    elif kind in ("url","git-subdir","git"):
        url = spec.get("url")
    else:
        return ""
    if not isinstance(url,str) or not re.fullmatch(r"https://(?:github|gitlab)\.com/[\w./-]+", url, re.ASCII):
        return ""
    try:
        addr = urllib.parse.urlsplit(url)
        parts = safe_parts(addr.path.lstrip("/"))
        if len(parts) < 2 or addr.hostname == "github.com" and len(parts) != 2 or "-" in parts:
            return ""
        url = url.rstrip("/").removesuffix(".git")
        sha = spec.get("sha")
        if sha and (not isinstance(sha,str) or not re.fullmatch("[0-9a-fA-F]{7,64}",sha)):
            return ""
        ref = sha or spec.get("ref") or "HEAD"
        if not isinstance(ref, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]+",ref):
            return ""
        path = ""
        # Some catalog entries use "url" with a path, even for pinned subdirectories.
        if kind == "git-subdir" or "path" in spec:
            path = spec.get("path")
            if not isinstance(path,str) or not path:
                return ""
            segments = safe_parts(path)
            if not segments and kind == "git-subdir":
                return ""
            path = "/".join(urllib.parse.quote(p,safe="") for p in segments)
        if path or ref != "HEAD":
            url += ("/-/tree/" if addr.hostname=="gitlab.com" else "/tree/") + ref
        if path:
            url += "/" + path
        remote_archive(url)
        return url
    except (ConversionError,ValueError):
        return ""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ConversionError("Serverul cere redirecționare. Descarcă arhiva și selecteaz-o local.")


def download(url: str, file: Path):
    from model import VERSION
    request = urllib.request.Request(url, headers={"User-Agent": f"Claude-Codex-Converter/{VERSION}"})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=30) as response, file.open("xb") as dst:
            while chunk := response.read(128 * 1024):
                if dst.tell() + len(chunk) > 160 * MIB:
                    raise ConversionError("Descărcarea depășește 160 MB. Alege un folder local.")
                dst.write(chunk)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        status = f" HTTP {exc.code}." if isinstance(exc, urllib.error.HTTPError) else ""
        raise ConversionError(f"Descărcarea a eșuat.{status} Verifică linkul sau selectează un ZIP local.") from exc


@contextmanager
def source_path(source: str):
    value = source.strip().strip('"')
    if not value:
        raise ConversionError("Alege un folder, o arhivă ZIP sau un fișier Markdown.")
    with tempfile.TemporaryDirectory(prefix="cc-input-") as tmp:
        folder = Path(tmp)
        if "://" in value:
            link, subsection, project = remote_archive(value)
            archive = folder / "source.zip"
            download(link, archive)
            remote_root = folder / "download" / project
            group = PurePosixPath(subsection).parent.name.lower()
            if subsection.lower().endswith(".md") and group in ("agents", "output-styles"):
                remote_root = remote_root / group
            path = extract(archive, remote_root, subsection)
        else:
            path = Path(value).expanduser().resolve()
        if not path.exists():
            raise ConversionError("Calea aleasă nu există. Verifică sursa.")
        if path.is_file() and path.suffix.lower() == ".zip":
            path = extract(path, folder / slug(path.stem))
        if path.is_file() and path.name.lower() == "plugin.json":
            if path.parent.name in {".claude-plugin", ".codex-plugin"}:
                path = path.parent.parent
            else:
                path = path.parent
        if path.is_dir() and path.name in (".claude-plugin", ".codex-plugin"):
            path = path.parent
        yield path
