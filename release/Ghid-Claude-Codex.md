# Claude → Codex · Ghid pentru Windows

**Versiunea 2.0.0** · Convertor local de skill-uri și pluginuri Claude Code

## Prima probă în 3 pași

1. Deschide **Claude-Codex.exe**. Aplicația conține Python și poate rula dintr-un folder în care ai drept de scriere. Executabilul este construit local și nu are semnătură digitală.
2. Selectează **Exemplu-Atelier.zip**, fără să îl dezarhivezi. Apasă **Convertește și verifică**, apoi **Vezi raportul**. Dacă ai Codex CLI compatibil, vei vedea un plugin recunoscut, două skill-uri și zero erori.
3. Dacă vrei să folosești exemplul în Codex, alege `atelier`, apasă **Instalează în Codex** și confirmă. Deschide un chat nou și încearcă una dintre cererile de mai jos.

```text
$atelier:rezumat Echipa a testat 12 clădiri. Două au probleme de iluminare. Următoarea verificare este vineri.
```

```text
$atelier:titlu Cum am îmbunătățit iluminarea într-un oraș virtual
```

Poți încheia proba după pasul 2. Conversia și verificarea lasă profilul tău Codex neschimbat.

## Importă propriul plugin

În câmpul **Sursă**, lipește un link public HTTPS de pe GitHub sau GitLab ori alege un folder, o arhivă ZIP, un `SKILL.md`, o comandă Markdown, `plugin.json` sau `marketplace.json`. Pentru a include toate resursele, alege folderul complet al pluginului. Dacă selectezi un fișier din `agents`, convertorul îl tratează ca rol. Pentru o adresă privată, un server găzduit separat sau o ramură cu `/` în nume, folosește o copie locală.

Poți lipi și linkul **Raw** al unui fișier de pe GitHub sau GitLab ori adresa **Download ZIP** de pe GitHub. Pentru un `SKILL.md` este inclus și folderul său cu resurse. Pentru un fișier individual din `output-styles`, stilul poate fi activat la cerere. Descărcările folosesc arhiva publică a proiectului. Pentru depozite mari, alege copia locală a subfolderului.

Poți încerca [pluginul code-review](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/code-review) sau [colecția de skill-uri Anthropic](https://github.com/anthropics/skills). La importul unui catalog, sursele externe apar separat în **Vezi raportul**. Selectează una, apasă **Folosește linkul**, verifică adresa și pornește conversia. Fiecare sursă externă se descarcă numai la cererea ta.

- **Nume nou** se aplică unui singur plugin. Lasă câmpul gol pentru cataloage. Alege un nume diferit dacă există deja un plugin activ cu același nume.
- **Doar skill-uri** exclude hook-urile și serverele MCP din manifest și elimină dependențele din `agents/openai.yaml`. Skill-urile pot conține în continuare scripturi, fișiere auxiliare și instrucțiuni care cer acces la servicii.
- **Folder de destinație** indică locul unde se va crea un catalog nou. Implicit este `Conversii` lângă executabil. Alege un folder stabil în afara sursei. Fiecare reluare produce un rezultat separat.

În folderul rezultat, `raport.md` conține comenzile de invocare și observațiile. `raport.json` conține și datele pentru automatizare. În `plugins` găsești pachetele generate, iar `.agents/plugins/marketplace.json` este catalogul local.

## Cum citești rezultatul

| Mesaj | Ce înseamnă |
| --- | --- |
| Recunoscut de Codex | Codex CLI a citit pluginul într-un profil temporar, iar componentele detectate corespund celor generate. |
| Verificat local | Verificarea structurii s-a încheiat. Validarea cu Codex a fost omisă. |
| Codex CLI indisponibil | Verifică dacă `codex --version` funcționează, apoi redeschide aplicația. Fără un CLI compatibil poți genera fișiere, dar instalarea din aplicație rămâne inactivă. |
| De verificat | Citește observația înainte de instalare. Poate fi vorba despre un script, o dependență, o permisiune sau o diferență de comportament. |
| De adaptat | O funcție Claude necesită intervenție manuală sau a fost omisă. Restul pluginului poate fi utilizabil. |
| Eroare | Consultă detaliile, corectează o copie a sursei și repetă importul. Un plugin cu erori nu poate fi instalat din interfață. |

**Recunoașterea nu garantează comportament identic.** Verificarea obișnuită citește pachetele fără să execute scripturile, hook-urile sau serverele lor. O comandă Claude devine un skill. Un agent devine un rol în conversația curentă și pierde sesiunea sau memoria proprie. Argumentele și limitele de interacțiune sunt explicate în instrucțiuni. Verifică separat permisiunile în Codex. Unele evenimente Claude și opțiuni de execuție condiționată rămân de adaptat.

Înainte de instalare, verifică proveniența, licența, fișierele copiate, comenzile și conexiunile. Filtrele pentru nume de fișiere private și valori sensibile acoperă cazuri comune. Verifică separat codul și datele care ar putea conține secrete. Nu introduce tokenuri în linkuri. Dacă raportul cere o variabilă de mediu, configureaz-o local pentru serviciul respectiv.

**Instalarea** înregistrează catalogul local în profilul Codex activ și activează pluginul selectat. Păstrează folderul rezultat. Dacă modifici pachetul după verificare, aplicația cere o nouă conversie. Dacă vrei să retragi pluginul, îl poți dezactiva sau dezinstala din lista de pluginuri Codex.

## Servere de limbaj

Poți selecta un plugin de limbaj sau un fișier `.lsp.json`. Convertorul generează un skill de inspecție și, pentru programele compatibile, un adaptor MCP. **Ai nevoie de Python 3.10+ în PATH pentru adaptor**, separat de Python inclus în aplicație. Executabilul de conversie nu instalează automat servere, biblioteci sau compilatoare.

1. Verifică în raport comanda cerută și dacă serverul a fost găsit în PATH. Poți verifica manual în PowerShell cu `Get-Command python, pyright-langserver` pentru exemplul Python.
2. Pentru a obține definiții, referințe sau erori de tip, folosește un proiect de încredere cu serverul și dependențele lui configurate. Redeschide Codex după schimbarea PATH. Serverul poate citi configurația proiectului și porni instrumente de compilare.
3. După instalarea pluginului, deschide un chat nou în proiect. Înlocuiește numele fișierului din exemplu.

```text
$pyright-lsp:inspect-pyright Verifică starea serverului și arată-mi definițiile și erorile de tip din src/main.py.
```

Fără server sau cu **Doar skill-uri**, poți cere o listă de simboluri ori căutarea unui text în fișier. Aceste operații locale lucrează pe câte un fișier UTF-8 de maximum 2 MiB. Căutarea după text poate include comentarii și omite referințe din alte fișiere. Analiza semantică depinde de operațiile implementate de fiecare server.

| Limbaj verificat | Program căutat în PATH | Ce merită verificat |
| --- | --- | --- |
| C++ | `clangd` | Pentru un proiect complet, configurația de compilare |
| C# | `csharp-ls` | SDK-ul .NET compatibil și proiectul restaurat |
| Go | `gopls` | Go și modulul proiectului |
| Java | `jdtls` | `JAVA_HOME` și versiunea de Java cerută de server |
| Kotlin | `kotlin-lsp` | Mediul Java, importul modulului și directoarele de surse declarate în proiect |
| Lua | `lua-language-server` | Distribuția completă a serverului |
| PHP | `intelephense` | Node.js și pachetul serverului |
| Python | `pyright-langserver` | Node.js și Pyright |
| Ruby | `ruby-lsp` | Ruby, Bundler, `Gemfile.lock` și bibliotecile proiectului |
| Rust | `rust-analyzer` | Mediul Rust și un proiect `Cargo.toml` sau `rust-project.json` care include fișierul |
| Swift | `sourcekit-lsp` | SDK-ul cu biblioteca standard, configurația de compilare și indexul proiectului |
| TypeScript | `typescript-language-server` | Node.js și o versiune TypeScript cu `tsserver.js` |

La prima deschidere a unui proiect, serverul poate încă să indexeze fișierele. Pentru C#, Kotlin, Ruby, Rust și Swift, adaptorul repetă pentru scurt timp cererile de navigare care nu au primit un rezultat util. Dacă apare un avertisment, verifică structura proiectului, așteaptă terminarea indexării și repetă căutarea. Adaptorul nu compilează singur proiectul pentru a crea un index.

## Culori și stiluri de răspuns

Pentru [theme-examples](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/theme-examples), alege **Vezi raportul → Deschide galeria**. Poți filtra și copia o paletă chiar fără instalarea pluginului. În Codex, alege **Settings → Appearance**, selectează modul deschis sau închis și folosește **Import** dacă este disponibil. Poți introduce și culorile de fundal, text și accent din galerie. Pentru CLI, copiază fișierul `.tmTheme` în subfolderul `themes` din `CODEX_HOME` (implicit `%USERPROFILE%\.codex\themes`) și folosește `/theme`. Paletele statice păstrează culorile de bază. Animațiile, sunetul și interacțiunile Claude rămân în sursă.

Fișierele Markdown din `output-styles` devin skill-uri la cerere. Pentru stilurile `learning-output-style` și `explanatory-output-style`, un mesaj fix de pornire poate fi transformat într-un hook pentru PowerShell și Unix. Alege **Doar skill-uri** pentru a folosi mesajul la cerere, fără hook de pornire.

## Ce am verificat în versiunea 2

În copia de test a [catalogului Anthropic](https://github.com/anthropics/claude-plugins-official), Codex a recunoscut 55 din 55 de pluginuri locale, cu 133 de skill-uri, 25 de servere MCP și 10 hook-uri. Cele 260 de surse externe au fost listate separat. O sursă Xcode care cere o comandă de sistem a fost omisă. Catalogul public se poate schimba.

În Codex CLI 0.174.0 și 0.177.1 am verificat pe 12 servere de limbaj lista de simboluri, detaliile despre un simbol, definiția lui și locurile în care este folosit în fișier. Am folosit proiecte mici și dependențe instalate temporar. Pentru Python și TypeScript am verificat și detectarea erorilor de tip. Am verificat formatele celor 38 de palete. Ambele versiuni au găsit toate cele 135 de skill-uri instalate în modul **Doar skill-uri**, inclusiv cele două stiluri de răspuns.

În `Compatibilitate.html` poți căuta fiecare plugin local și poți vedea ce trebuie adaptat sau verificat. 33 de pachete necesită cel puțin o adaptare pe sistemul de test în configurația obișnuită. Pentru o extensie nouă citește constatările proprii din raport, inclusiv operațiile omise și dependențele.

Pentru un plugin extern, deschide secțiunea **Surse externe** din același fișier. Caută numele, copiază adresa și lipește-o în câmpul **Sursă** al aplicației. Unele nume trimit la aceeași adresă. Am verificat că adresele păstrează proiectul, versiunea și subfolderul din catalog pentru toate cele 260 de intrări. Am testat și conversia pluginurilor `atomic-agents`, `revenuecat` (alias `rc`) și `zilliz`. Celelalte adrese au fost verificate ca format și destinație declarată. Disponibilitatea și funcționarea fiecărui plugin depind de sursă și de mediul tău.

## Folosește convertorul dintr-un chat Codex

Arhiva **Claude-Codex-Plugin.zip** conține pluginul opțional `import-claude`, codul-sursă complet și testele. Pentru varianta din chat ai nevoie de Python 3.10 sau mai nou disponibil prin comanda `python`. Biblioteca YAML este inclusă.

1. Alege `Claude-Codex-Plugin.zip` ca sursă în aplicație. Apasă **Convertește și verifică**.
2. Inspectează rezultatul și instalează pluginul `import-claude` dacă dorești utilizarea din chat.
3. Într-un chat nou, încearcă o conversie.

```text
$import-claude:converteste https://github.com/anthropics/claude-plugins-official/tree/main/plugins/code-review
```

## Pentru linia de comandă

Dezarhivează `Claude-Codex-Plugin.zip`. Deschide PowerShell în folderul care conține `skills` și înlocuiește calea exemplului cu cea a sursei tale.

```powershell
python -B -X utf8 .\skills\converteste\scripts\convertor.py --output .\Conversii --strict --json -- "C:\Extensii\Exemplu-Atelier.zip"
```

Adaugă opțiunile înainte de `--`. Folosește `--skills-only` pentru a omite integrările, `--no-verify` pentru verificarea exclusiv locală sau `--name nume` pentru redenumire. Numai dacă dorești să schimbi profilul activ, `--install nume` solicită instalarea directă a pluginului verificat. Această opțiune CLI nu mai afișează dialogul de confirmare.

Codul de ieșire `0` indică finalizarea, `1` indică o eroare de procesare, iar `2` poate indica o comandă invalidă sau observații rămase în modul `--strict`. Folosește scriptul Python pentru a citi rezultatul JSON în terminal. Executabilul Windows este o aplicație grafică fără consolă.

### Teste și reconstruire

```powershell
python -B -X utf8 -m unittest discover -s .\skills\converteste\scripts\tests
```

Testele de integrare se activează opțional cu `$env:TEST_CODEX = '1'` înaintea comenzii. Ele folosesc profiluri Codex temporare și servere MCP locale de probă prin stdio și HTTP. Datele de autentificare sunt fictive. Pentru a reconstrui aplicația pe Windows, folosește Python cu Tkinter și PyInstaller, apoi rulează `python .\skills\converteste\scripts\build_windows.py`. Versiunea distribuită a fost construită cu Python 3.13 și PyInstaller 6.22.3. Licența PyYAML 6.0.3 se află în `skills/converteste/scripts/yaml/LICENSE`.

Pentru detalii despre diferențele de format, consultă [ghidul OpenAI pentru pluginuri Claude](https://developers.openai.com/plugins/guides/submit-claude-plugin) și [documentația skill-urilor Claude Code](https://code.claude.com/docs/en/skills).
