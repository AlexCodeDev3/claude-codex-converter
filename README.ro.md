<div align="center">

# Convertor Claude → Codex

**Folosește extensiile Claude Code în fluxul tău de lucru din Codex.**

Transformă skill-uri, comenzi, roluri, hook-uri, integrări MCP/LSP și cataloage de pluginuri în pachete locale compatibile cu Codex. Include o aplicație Windows și un raport care arată ce trebuie verificat.

[![Ultima versiune](https://img.shields.io/github/v/release/AlexCodeDev3/claude-codex-converter?display_name=tag&style=flat-square&color=5b63f6)](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest)
[![Platformă](https://img.shields.io/badge/platform%C4%83-Windows-1685d1?style=flat-square)](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest)
[![Limbaj](https://img.shields.io/badge/limbaj-Python-3776ab?style=flat-square)](https://www.python.org/)

<br>

[⬇ Descarcă aplicația](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest/download/Claude-Codex.exe) · [Încearcă exemplul](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest/download/Exemplu-Atelier.zip) · [Raport de compatibilitate](docs/Compatibilitate.html) · [English](README.md)

<br>

![Extensii Claude Code transformate în pachete pentru Codex](docs/converter-banner.png)

</div>

## Începe aici

1. Descarcă **Claude-Codex.exe** și **Exemplu-Atelier.zip** din [ultima versiune](https://github.com/AlexCodeDev3/claude-codex-converter/releases/latest).
2. Deschide aplicația și selectează arhiva exemplu pentru a încerca o conversie.
3. Selectează un folder, o arhivă, un fișier sau un URL public HTTPS GitHub/GitLab. Verifică raportul și fișierele generate înainte de instalare.

Executabilul include Python. Scripturile bridge MCP/LSP generate au nevoie de Python 3.10+ și de dependențele serverului ales; convertorul nu instalează automat aceste dependențe.

## Ce poate converti

| Sursă Claude Code | Rezultat pentru Codex |
| --- | --- |
| Skill-uri, comenzi și roluri | Structură de skill/plugin Codex |
| Hook-uri și cataloage de pluginuri | Setări recunoscute și note de compatibilitate |
| Configurații MCP și LSP | Configurații adaptate și scripturi bridge opționale |
| Fișiere locale sau repository-uri publice | Raport cu elementele care trebuie verificate |

Consultă [raportul interactiv de compatibilitate](docs/Compatibilitate.html) pentru detalii despre recunoaștere și adaptare. Recunoașterea unui element nu garantează că va funcționa fără modificări: unele extensii depind de API-uri Claude, credențiale, servicii, hook-uri sau comenzi specifice sistemului de operare.

## Ce include

- **Aplicație desktop pentru Windows** — convertește un folder, o arhivă, un fișier sau un URL public.
- **Skill convertor pentru Codex** — [pachet instalabil](release/Claude-Codex-Plugin.zip) pentru conversii ghidate din Codex.
- **Exemplu și ghid** — [arhivă demonstrativă](release/Exemplu-Atelier.zip) și [ghid în română](docs/Ghid-Claude-Codex.md).
- **Raport de compatibilitate** — verifică funcțiile recunoscute și pașii manuali înainte de folosire.

## Construire din sursă

Necesită Python 3.10+. Construirea executabilului desktop necesită Windows.

```powershell
python -m unittest discover -s converter/tests -v
python -m pip install pyinstaller
python converter/build_windows.py --out release --work build
```

Parserul YAML inclus este în `converter/yaml`; licența sa este inclusă în `converter/yaml/LICENSE`.

## Siguranță și limite

> Proiect comunitar, fără afiliere sau susținere din partea Anthropic ori OpenAI. Conversia nu garantează comportament identic. Verifică fișierele generate, permisiunile, scripturile și credențialele înainte de instalarea sau rularea unei extensii.

## Feedback

Te rugăm să [deschizi un issue](https://github.com/AlexCodeDev3/claude-codex-converter/issues) cu tipul sursei, versiunea Codex, versiunea convertorului și un fragment anonimizat din raport. Nu atașa chei API, arhive private sau cod proprietar. Sunt binevenite rapoartele reproductibile și pull request-urile.
