# Convertor Claude → Codex

![Ilustrație cu extensii transformate în pachete compatibile cu Codex](docs/converter-banner.png)

Transformă skill-uri, comenzi, roluri, hook-uri, servere MCP, configurații LSP și cataloage de pluginuri Claude Code în pachete locale pentru Codex. Include aplicație Windows, plugin skill pentru Codex și raport interactiv de compatibilitate.

> Proiect comunitar, fără afiliere sau susținere din partea Anthropic ori OpenAI. Conversia nu garantează comportament identic. Verifică fișierele generate, permisiunile, scripturile și credentialele înainte să instalezi un plugin.

## Încearcă pe Windows

1. Descarcă `Claude-Codex.exe`, `Exemplu-Atelier.zip` și `Ghid-Claude-Codex.md` din [ultima versiune](../../releases/latest).
2. Deschide aplicația și selectează arhiva exemplu pentru o conversie demonstrativă.
3. Pentru pluginurile proprii, selectează un folder, o arhivă, un fișier sau un link public HTTPS GitHub/GitLab. Citește raportul înainte de instalare.

Executabilul include Python. Adaptoarele MCP/LSP generate au nevoie de Python 3.10+ și de dependențele serverului ales. Convertorul nu instalează automat aceste dependențe.

## Fișiere utile

- [Raport interactiv de compatibilitate](docs/Compatibilitate.html)
- [Ghidul în română](docs/Ghid-Claude-Codex.md)
- [Pachet plugin Codex](release/Claude-Codex-Plugin.zip)
- [Pachet exemplu](release/Exemplu-Atelier.zip)

Raportul descrie ce a recunoscut convertorul și ce trebuie adaptat sau verificat. Recunoașterea nu garantează funcționarea. Unele funcții depind de API-uri Claude, credențiale, servicii, hook-uri sau comenzi de sistem.

## Construire din sursă

Necesită Python 3.10+; construirea aplicației grafice necesită Windows.

```powershell
python -m unittest discover -s converter/tests -v
python -m pip install pyinstaller
python converter/build_windows.py --out release --work build
```

Parserul YAML inclus este în `converter/yaml`; licența sa este inclusă în `converter/yaml/LICENSE`.

## Feedback și contribuții

Deschide un issue cu tipul sursei, versiunea Codex, versiunea convertorului și un fragment anonimizat din raport. Nu atașa chei API, arhive private sau cod proprietar. Sunt binevenite rapoartele reproductibile și pull request-urile.

Vezi [README.md](README.md) pentru engleză.
