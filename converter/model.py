"""Data returned by the importer and its two reports."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from sources import ConversionError, linked, write_json

VERSION = "2.0.0"
INDEX = ".agents/plugins/marketplace.json"
TOPIC = {"error": "Eroare", "manual": "De adaptat", "review": "De verificat", "info": "Info"}
VERIFY = {"ok": "Recunoscut de Codex", "skipped": "Verificat local", "failed": "Verificare Codex eșuată",
          "unavailable": "Codex CLI indisponibil"}


@dataclass
class Finding:
    level: str
    where: str
    message: str


@dataclass
class Package:
    name: str
    mode: str
    skills: list[str] = field(default_factory=list)
    commands: int = 0
    agents: int = 0
    styles: int = 0
    languages: list[dict] = field(default_factory=list)
    palettes: list[dict] = field(default_factory=list)
    gallery: str = ""
    servers: list[str] = field(default_factory=list)
    hooks: list[str] = field(default_factory=list)
    required_env: list[str] = field(default_factory=list)
    notes: list[Finding] = field(default_factory=list)
    verification: str = "skipped"
    detected: dict = field(default_factory=dict)
    digest: str = ""

    def note(self, level: str, where: str, message: str):
        item = Finding(level, where, message)
        if item not in self.notes:
            self.notes.append(item)

    @property
    def included(self):
        return bool(self.digest)

    @property
    def installable(self):
        return (self.included and self.verification == "ok" and
                not any(n.level == "error" for n in self.notes))

    def status(self):
        if not self.included:
            return "Omis"
        if any(n.level == "error" for n in self.notes):
            return "Eroare"
        return VERIFY[self.verification]


@dataclass
class Report:
    catalog: str
    packages: list[Package] = field(default_factory=list)
    notes: list[Finding] = field(default_factory=list)
    codex: str = ""
    digest: str = ""
    converter: str = VERSION
    external: list[dict] = field(default_factory=list)

    def note(self, level: str, where: str, message: str):
        item = Finding(level, where, message)
        if item not in self.notes:
            self.notes.append(item)

    @property
    def active(self):
        return [p for p in self.packages if p.included]

    def count(self, level: str) -> int:
        return sum(n.level == level for item in [self, *self.packages] for n in item.notes)

    def totals(self):
        return dict(plugins=len(self.active), external=len(self.external), skills=sum(len(p.skills) for p in self.active),
                    skipped=len(self.packages)-len(self.active), styles=sum(p.styles for p in self.active),
                    lsp=sum(len(p.languages) for p in self.active),
                    on_path=sum(bool(s["on_path"]) for p in self.active for s in p.languages),
                    palettes=sum(len(p.palettes) for p in self.active),
                    mcp=sum(len(p.servers) for p in self.active), hooks=sum(len(p.hooks) for p in self.active),
                    verified=sum(p.verification == "ok" for p in self.active),
                    manual=self.count("manual"), review=self.count("review"), errors=self.count("error"))

    def clean(self):
        t = self.totals()
        return bool(t["plugins"] and t["verified"] == t["plugins"] and
                    not any(t[k] for k in ("manual", "errors", "review")))

    def markdown(self):
        t = self.totals()
        out = ["# Raport de conversie Claude → Codex", "",
               f"**{t['verified']} din {len(self.packages)} pluginuri locale recunoscute de Codex**  ",
               f"{t['plugins']} incluse · {t['skipped']} omise · {t['external']} surse externe separate  ",
               f"{t['skills']} skill-uri · {t['mcp']} servere MCP · {t['hooks']} hook-uri  ",
               f"{t['lsp']} adaptoare de limbaj · {t['on_path']} servere găsite în PATH · "
               f"{t['palettes']} palete · {t['styles']} stiluri de răspuns  ",
               f"{t['manual']} de adaptat · {t['review']} de verificat · {t['errors']} erori",
               "", f"Catalog local `{self.catalog}` · Convertor {VERSION} · {self.codex or 'Fără test Codex CLI'}",
               "", "Verificarea prin `plugin/read` compară componentele descoperite de Codex cu cele generate. "
               "Nu execută scripturile, hook-urile sau serverele din pachet. Autentificarea, dependențele și "
               "comportamentul în lucru necesită o probă separată.", ""]
        def findings(notes):
            for level in TOPIC:
                for n in notes:
                    if level == n.level:
                        out.append(f"- **{TOPIC[level]}** · `{plain(n.where)}` — {plain(n.message)}")
            if notes:
                out.append("")
        findings(self.notes)
        for p in self.packages:
            out.extend([f"## {p.name}", "", f"{p.mode} · **{p.status()}**", ""])
            if p.skills and p.included:
                out.extend([f"Invocări în Codex ({p.commands} comenzi și {p.agents} agenți adaptați ca skill-uri)", ""])
                out.extend(f"- `${p.name}:{s}`" for s in p.skills)
                out.append("")
            if p.languages and p.included:
                for lang in p.languages:
                    state = "găsit în PATH" if lang["on_path"] else "lipsește din PATH"
                    mode = "MCP" if lang["server"] else "doar căutare locală"
                    out.append(f"- `{lang['command']}` · {state} · {mode} · " + ", ".join(lang["extensions"]))
                out.extend(["","Pentru căutarea locală ai nevoie de Python 3.10 sau mai nou. "
                            "Analiza semantică prin MCP necesită și programul de limbaj. "
                            "Prezența în PATH nu confirmă funcționarea lui.",""])
            if p.gallery and p.included:
                out.extend([f"[Galerie cu {len(p.palettes)} palete pentru Codex](plugins/{p.name}/{p.gallery})", ""])
            for key, items in [("MCP", p.servers), ("Hook-uri", p.hooks), ("Variabile de mediu", p.required_env)]:
                if items:
                    out.extend([f"**{key}** · " + ", ".join(f"`{plain(i)}`" for i in items), ""])
            if p.detected and p.verification == "failed":
                out.extend(["Componentele citite de Codex", "", "```json",
                            json.dumps(p.detected, ensure_ascii=False, indent=2), "```", ""])
            findings(p.notes)
        if any(p.installable for p in self.active):
            out.extend(["## Instalare opțională", "",
                        "Inspectează fișierele și permisiunile. Păstrează acest folder într-un loc stabil. "
                        "Instalează din aplicație sau deschide PowerShell în folderul raportului. "
                        "Adaugă o singură dată catalogul.", "",
                        '```powershell', 'codex plugin marketplace add (Get-Location).Path', '```', '',
                        "Alege o singură comandă pentru pluginul dorit.", "",
                        "```powershell"])
            out.extend(f'codex plugin add "{p.name}@{self.catalog}"' for p in self.active if p.installable)
            out.extend(["```", "", "Deschide un chat nou și încearcă o invocare de mai sus. "
                        "Aprobă numai hook-urile și conexiunile pe care le-ai verificat.", ""])
        if self.external:
            out.extend(["## Surse externe disponibile separat", "",
                        "Aceste proiecte sunt declarate în catalog. Pentru a importa unul, copiază adresa în câmpul Sursă. "
                        "Păstrează versiunea indicată în link când catalogul specifică o revizie.", ""])
            out.extend(f"- [{s['name']}]({s['url']})" for s in self.external)
            out.append("")
        return "\n".join(out)

    def save(self, root: Path):
        write_json(root / "raport.json", {**asdict(self), "totals": self.totals()})
        (root / "raport.md").write_text(self.markdown(), encoding="utf-8")


def plain(value: str):
    return re.sub(r"\s+", " ", str(value)).translate(str.maketrans(
        {"`": "'", "<": "‹", ">": "›", "[": "(", "]": ")", "*": "•", "\\": "/"}))[:600]


def fingerprint(root: Path, *, catalog=False) -> str:
    """Bind installation to the exact reviewed content, including filenames."""
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if linked(path):
            raise ConversionError("Pachetul generat conține legături externe.")
        if catalog and path.parent == root and path.name in ("raport.md", "raport.json"):
            continue
        if path.is_file():
            digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
            digest.update(path.stat().st_size.to_bytes(8, "big"))
            with path.open("rb") as src:
                for data in iter(lambda: src.read(256 * 1024), b""):
                    digest.update(data)
    return digest.hexdigest()
