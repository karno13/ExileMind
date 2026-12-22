# Stan prac | 0.1

## 2026-12-22 • Nowy pulpit postaci

Panel otwiera Moje postacie. Dodano boczną nawigację, lokalną ilustrację ranger.png, ikony SVG, podział raportu i ustawień, wykres odporności i filtry rankingu. Ilustracja jest wspólnym motywem, niezależnym od klasy. Obliczenia bez zmian.

Przeszły 22 testy (panel, e05a, build_links, advisor, e04b i test HTTP bazy wiedzy E04A), node --check oraz ponownie dwa testy panelu po korekcie pustej biblioteki. Edge bez okna przy 492, 876 i 1416 px bez poziomego przepełnienia strony. Zapisany częściowy raport Ice Shot dał 12 wierszy, 4 ze wzrostem DPS, 8 bez wzrostu kosztu many. Sprawdzono także symulację pustej biblioteki. Nie wykonywano nowej optymalizacji ani testu na fizycznym telefonie.

Następny krok po zamknięciu starego serwera to `.\start_panel.cmd` i sprawdzenie filtrów w Przeglądzie.

## 2026-12-22 • Panel do testów

Odświeżono trzy zakładki, nawigację, tabele i statusy. Moje postacie pokazują Combined DPS, życie i TotalEHP z pomiaru, a import, zarządzanie i szczegóły można zwinąć. Kreska oznacza brak wartości. Bez zmian w obliczeniach.

Przeszło 21 testów (panel, e05a, build_links, advisor, e04b). Edge bez okna przy 492 i 1342 px pokazał trzy karty pomiaru i brak poziomego przepełnienia strony w każdej zakładce. Po korekcie etykiet ponownie sprawdzono składnię JS, dwa testy panelu i wygenerowano podgląd. Nie uruchamiano nowej sesji obliczeń przez UI. Następny krok to `.\start_panel.cmd` i sprawdzenie raportu w zakładce Moje postacie.

## 2026-12-22 • Automatyczne porównania w My Characters

Przycisk „Zoptymalizuj moją postać” uruchamia pomiar, maksymalnie 5 × 4 pojedyncze zamiany, ponowny import zwycięzców i zapis raportu dla wersji i grupy. Ranking DPS pokazuje także zmiany many/s i TotalEHP. Kontrole legalności i wymagań pozostają aktywne. Tryb automatyczny oznacza braki bazy jako wynik częściowy i odrzuca nowe braki. Sprzęt i ścieżki do 10 punktów to hipotezy. Brak optymalizacji cen, kombinacji i bezpośredniego pomiaru zmian drzewka.

Lokalny test Ice Shot dał 12 pomiarów, najlepsza zamiana Ice Bite I → Cold Attunement 1489,9 → 1689,7 Combined DPS (+13,41%). Wynik częściowy, m.in. nieobsługiwany efekt Ice Bite I. Przeszło 19 testów (advisor, build_links, e02_support_opt, e05a, panel), node --check oraz próba renderowania zapisanego raportu w Node z atrapą DOM. Następny krok to restart przez `.\\start_panel.cmd` i odczyt raportu w My Characters.

## 2026-12-22 • Profil poe.ninja

Panel rozpoznaje adres profilu i pokazuje odnośnik oraz instrukcję importu kodu PoB2 lub XML. Pobranie profilu wymagało weryfikacji Cloudflare. Automatyczny import profilu pozostaje niedostępny. Przeszło 12 testów importu i panelu oraz kontrola składni JS. Następny krok to uruchomienie `.\start_panel.cmd` i wklejenie kodu PoB2.

## 2026-12-22 • Import linków PoB2

My Characters przyjmuje publiczny link do buildu przy imporcie postaci i dodawaniu wersji. Pobieranie HTTPS ograniczono do pobb.in, poe.ninja i poe2db.tw bez przekierowań, do 2 MiB kodu. Profile graczy i automatyczna synchronizacja pozostają poza zakresem.

11 testów przeszło (`tests.test_build_links`, `tests.test_e05a`, `tests.test_panel`). Pobranie z pobb.in na żywo dało poprawny XML PoB2 (102413 znaków). Pozostałe serwisy sprawdzono na symulowanych odpowiedziach. Następny krok to uruchomienie `.\start_panel.cmd` i import własnego linku.

## 2026-12-22 • E05A | My Characters, analiza i eksperyment wymiany supportu

- Kontynuacja lokalnego punktu kontrolnego poniżej. Panel i `exilemind/characters/service.py` łączą wersje XML, pomiary, preferencje, historię i porównania z PoB2 i bazą wiedzy. Rozszerzono E02 oraz E03 o wybór grupy z eksportu. Poprawiono obsługę trzech zestawów broni, odzysku many, niepełnych strumieni zlib i zachowania bajtów XML. Szczegóły audytu i obsługi w [docs/E05A.md](docs/E05A.md).
- Ponowna inwentaryzacja Fireball wykazała 888 wpisów innych niż tabele, 119/130 dostępnych metryk, 28 dopasowań i 3 niejednoznaczności. KnowledgeQuery zwróciło 238 hipotez. Porównanie Efficiency I z Considered Casting potwierdziło +15,4882% CombinedDPS i +37,3913% kosztu many/s w PoB2. Źródłem jest publiczny przykład, nie pomiar z gry.
- Testy `python -m unittest -v` w piaskownicy dały 39/42, trzy testy HTTP zablokował WinError 10013. Powtórka z dostępem do localhost po poprawce kolejności zamykania SQLite zaliczyła 15/15, w tym wszystkie trzy HTTP i sześć E05A. `node --check exilemind/panel.js` OK. Nie wykonano interaktywnego testu przeciągania w przeglądarce.
- Ograniczenia obejmują pojedynczą wymianę, ranking DPS bez cen i automatycznego wyboru według preferencji, osobną kolejkę NightRunner oraz brak walidacji w grze. Pełny etap synergii E05 pozostaje otwarty. Następny krok to kontrola importu przez przeciąganie w My Characters po uruchomieniu `.\.venv\Scripts\python.exe -m exilemind.panel`.

## 2026-12-22 • E05A (w toku) | Podetapy E05A.1–E05A.3 (Model danych, My Characters, metryki PoB2 i archetypy)

- Przeprowadzono audyt przedimplementacyjny na bazie `184a44c` (`36/36` testów bazowych `OK`, migracja `local/knowledge.sqlite3` do `v4`, `knowledge validate` `8/8 OK`, inwentaryzacja `887` pól skalarnych `mainOutput` w PoB2 `v0.27.0` oraz identyfikacja przyczyn `13` niejednoznacznych dopasowań w `exilemind/knowledge/character.py`).
- **E05A.1–E05A.2:** Wdrożono i przetestowano `exilemind/characters/{codec.py,preferences.py,parser.py,store.py}` (`CharacterStore` na `local/characters.sqlite3` w trybie `WAL`, niezmienne `original_xml`, wersje `v1..vN`, kodek kodów PoB2 `zlib` + Base64, porównywanie, archiwizacja, usuwanie po potwierdzeniu).
- **E05A.3:** Rozszerzono `exilemind/lua/pob2_bridge.lua` i `exilemind/adapter.py` (mutacje `replace_support`, `add_support`, `set_gem_stats`, dokładne `Fire/Cold/Lightning/ChaosResistMax` z `CalcDefence.lua`, flagi i typy aktywnej umiejętności, aktywne supporty na grupach gniazd) oraz wdrożono `exilemind/characters/{metrics.py,intelligence.py}` (`130` metryk w 4 domenach, `119/130` dostępnych dla `Fireball`, brakujące metryki ściśle `None`/`unavailable`, wieloetykietowa klasyfikacja archetypów z dowodami).
- Ograniczenia na tym punkcie kontrolnym: w trakcie wdrażania pozostają podetapy `E05A.4`–`E05A.9`.

## 2026-12-22 • E04B | Pierwsza rzeczywista migawka wag afiksów

- Zaimportowano `local/affix_weights.json` do `local/knowledge.sqlite3`. Migawka `cd5806e63af6` obejmuje zwykłą pulę `Wands` z patcha `0.5.0`. Zawiera 185 tierów 29 afiksów. Pochodzenie, wersję, licencję i zakres zapisano w `docs/E04B_SNAPSHOTS.md`.
- Sprawdzono pobrane pliki względem przypiętej rewizji POE2_HTC. Sumy 41 400 dla prefiksów i 73 000 dla sufiksów zgadzają się z wynikiem porównania źródła z Craft of Exile. Odczyt zwrócił wszystkie 185 zgodnych rekordów, ponowny import dał `unchanged`, a zapytanie o patch `1.0.0` zwróciło `unknown`.
- `knowledge validate` zaliczyło 8/8 kontroli. `python -m unittest -v tests.test_e04b` zaliczyło 6/6 testów. Migawka ma status `stale` ze względu na historyczną datę źródła. Surowe dane, migawka i SQLite pozostają w ignorowanym `local/`.
- E04B nadal obejmuje otwarte profile bossów i ceny oraz rozszerzenie pokrycia wag. Następny krok to zweryfikowanie pierwszego profilu bossa z przypiętego eksportu. Polecenie kontrolne dla bieżącej migawki to `.\.venv\Scripts\python.exe -m exilemind knowledge e04b sources affix_weights 0.5.0`.

## 2026-12-22 • Stała zgoda na samodzielną pracę

Zapisano w `AGENTS.md` stałą zgodę Piotra na samodzielną realizację zadań w granicach ExileMind bez ponownych potwierdzeń, również w kolejnych sesjach. Uprawnienia i zatwierdzenia wymuszane przez środowisko obowiązują zgodnie z mechanizmami narzędzi.
Sprawdzono diff i format dokumentacji. Weryfikacja obejmuje wyłącznie dokumentację.
Następny krok E04B to zweryfikowanie pierwszej rzeczywistej migawki wag i uruchomienie `.\.venv\Scripts\python.exe -m exilemind knowledge e04b snapshot-import local/affix_weights.json`.

## 2026-12-22 • E04B | Import migawek offline i weryfikacja grafu

- Zachowano zastane zmiany E04B. Migracja `v4` dodaje migawki JSON/CSV z wersją gry, pochodzeniem, historią, wykrywaniem sprzecznych wartości i wycofaniem. Dodano przykłady w `docs/E04B_SNAPSHOTS.md`.
- Sprawdzono audyt braków, mechaniki, analizę grafu, mapowanie eksportu postaci i widoki HTTP. Poprawiono filtrowanie braków po statusie, odczyt alternatywnych wariantów relacji, komunikat dla uszkodzonego CSV i obsługę równoległej migracji.
- Lokalna baza po imporcie PoB2 v0.27.0 ma 22 780 encji, 116 837 relacji i 4 122 oznaczone przypadki częściowego, nieprzetworzonego lub historycznego pokrycia. `knowledge validate` zaliczyło 8/8 kontroli. Publiczny fixture Fireball dał 18 dopasowań, 13 niejednoznacznych elementów i `CombinedDPS = 178,95` w symulacji PoB2.
- Testy E04B zaliczyły 6/6 przypadków, w tym migrację v3, wszystkie polecenia E04B, błędny CSV, HTTP oraz testowe migawki wag, profili bossów i cen. Składnia `panel.js` przeszła `node --check`.
- Pełny przebieg `.\.venv\Scripts\python.exe -m unittest -v`, uruchomiony przed rozszerzeniem testu CLI E04B, zaliczył 35/35 testów w 327,585 s. Po poprawkach i dodaniu testu CLI zaliczono osobno cały aktualny zestaw E04B (6/6).
- E04B pozostaje otwarty. Lokalna baza migawek produkcyjnych jest pusta. Dokumentacja wskazuje źródła do weryfikacji. Następny krok to potwierdzenie pochodzenia i patcha pierwszej rzeczywistej migawki, a następnie import w PowerShell przez `.\.venv\Scripts\python.exe -m exilemind knowledge e04b snapshot-import local/affix_weights.json`.

## 2026-12-22 • Przygotowanie E04A do publikacji na main

Commit obejmuje bazę wiedzy PoB2, CLI, panel, testy i dokumentację. Dane lokalne pozostają poza Git.
Sprawdzono składnię panel.js i pomoc CLI knowledge. Pełnej serii testów przy publikacji nie powtarzano.
Następne polecenie w PowerShell → `.\.venv\Scripts\python.exe -m unittest -v`.

## 2026-12-22 • Panel lokalny E08

Uruchom w PowerShell ` .\.venv\Scripts\python.exe -m exilemind.panel` lub otwórz `start_panel.cmd`.
Panel korzysta z NightRunner i CLI. Obsługuje start, pauzę, wznowienie ostatniej sesji,
ranking PoB2 i raport w `local/reports/panel/`. Weryfikacja HTTP na 127.0.0.1:8765
zwróciła bazę i 10 wariantów. Eksport MD, CSV i XML sprawdzony.
Unittest zgłosił OK dla 22 testów w 132,683 s (potok PowerShell zwrócił kod 1).
Testy obejmują blokadę podwójnego startu i obcych żądań. Node sprawdził składnię JS.
W osobnej tymczasowej bazie rzeczywisty proces PoB2 po pauzie i wznowieniu
zachował identyfikator i zapisał pomiar. Pozostaje ręczny test w przeglądarce
i sprawdzenie ciągłości pracy po zamknięciu panelu. E04–E07 pozostają otwarte.
Korekta opisu E03 poniżej — przy 234,76 DPS zużycie many na sekundę wzrosło
z 46,96 do 55,58. Dane pochodzą z PoB2.

- **E00:** Zwalidowany na Linuxie oraz na Windowsie 10 (`Python 3.12.10` w `.venv`, 3 testy `OK`, wznowienie `25/100 → 100/100`).
- **E01:** Kod, testy i benchmark wykonany na Windowsie 10 (`11/11` testów `unittest -v` `OK`, `3/3` deterministyczne powtórzenia, `30/30` prób benchmarku bez błędów na przypiętym `PathOfBuilding-PoE2` `v0.27.0` / `fe64d19f40608af7595d4a737441c7651aa33e2f` z `LuaJIT 2.1.1784580905 x64` i `lua-utf8.dll`). Ręczne porównanie z GUI w `local/reference.md` pozostaje otwarte wg `local/GUI_REFERENCE_INSTRUCTIONS.md`.
- **E02:** Ukończony na poziomie pomiarów PoB2 `v0.27.0` (`15/15` testów `unittest -v` `OK`). Zwycięzca slotu `#3`: `Fire Attunement` (`224.06 dps`, `+25.21%`), `fresh_reimport_verified=True`.
- **E03:** Silnik nocny wdrożony i przetestowany (`20/20` testów `unittest -v` `OK` + rzeczywista próba `60 s` na `local/research.sqlite3` z żywym `status`, łagodnym `stop` w `0.61 s` przy `22.41 s`, wznowieniem `resume` do `60.17 s` i `report`). Po weryfikacji `A → B → A` (`verified`, przyspieszenie `~10×`) trwały worker ocenił **`117` unikatowych kandydatów w `60.17 s`** (`done=35`, `unsupported=24`, `invalid=58`, `failed=0`) i odkrył lepszy wariant w slocie `#2`: **`G1S2:Elemental Penetration`** (`234.76 dps`, **`+31.19%`** vs baza przy niższym koszcie many!). **Otwarte kontrole Windows do ręcznego odhaczenia przez Piotra poza sesją AI:** próba `10 min` (`600 s`) w osobnym oknie po fizycznym zamknięciu VS Code oraz docelowa sesja nocna `8 h` (`28800 s`).
- **E04A:** Lokalna baza wiedzy PoE2/PoB2 w `local/knowledge.sqlite3` (`159.36 MB`, `WAL` + `FTS5`, migracje `v1`–`v3`, oddzielona od `local/research.sqlite3`) wdrożona i zwalidowana (`30/30` testów `unittest -v` `OK`, `8/8` kontroli `knowledge validate` `OK`). Zaimportowano **`22 780` encji w `29/29` kategoriach** (`18 658` `complete`, `4 122` `partial`/`legacy`) oraz **`116 837` relacji grafowych** (`114 392` `direct`, `2 445` `inferred`) ze `120` plików `vendor/pob2` (`v0.27.0`) w `22.39 s` (re-import idempotentny `17.50 s`, `+0 ~0 =22780 -0`; FTS5 mediana `0.831 ms`, `p95 = 1.33 ms`). Dodano 8 komend CLI `exilemind knowledge` oraz zakładkę **Knowledge Base** w panelu lokalnym z nieblokującym importem w tle.

Następny krok → Przejść do Etapu `E04B` (uzupełnienie bazy wiedzy offline o liczbowe wagi losowania afiksów, profile bossów PoE2 oraz lokalne migawki cen CSV/JSON) lub Etapu `E05` (lokalny moduł diagnostyki zaimportowanego buildu gracza i generator hipotez synergii `baza / A / B / A+B` na grafie `local/knowledge.sqlite3`).

## Dziennik kolejnych sesji

Dopisz datę, etap, środowisko, polecenia, wyniki, ścieżki dowodów, otwarte problemy i najbliższy krok.

### 2026-12-21 • Niezależny audyt początkowy (przed E01)
- **Środowisko:** Windows 10 Pro `10.0.19045` x64, CPU Intel Core i5-6600 (4C/4T @ 3.30 GHz), 16 GB RAM, wolne dyski `C:` 284.1 GB / `D:` 931.3 GB. Dostępny `winget` oraz klient gry PoE2 (Steam, poza zakresem ingerencji).
- **Braki środowiskowe (blokery Windows):** Brak zainstalowanego Pythona (`WindowsApps\python.exe` to tylko alias Microsoft Store, brak `py`/`pip`), brak `git` i repozytorium `.git`, brak `luajit`, brak kompilatora C/C++, brak zainstalowanego GUI *Path of Building Community (PoE2)* oraz brak `local/fixtures/base.xml` i `local/reference.md`. Aktywny plan zasilania Windows ma uśpienie AC ustawione na `30 min` (`0x708` s), a `ExecutionPolicy` w PowerShell to `Undefined` (`Restricted`).
- **Polecenia i wyniki testów:** Próba `python -m unittest -v` oraz `py -3 -m unittest -v` zakończona kodem `1` (`nie znaleziono Python`). Status wykonania testów E00 na Windows: `BLOCKED` (brak interpretera). Kod produkcyjny pozostał niezmodyfikowany zgodnie z zakresem audytu.
- **Zmiany i dowody:** Opracowano pełny raport audytu technicznego i architektonicznego w `INITIAL_AUDIT.md` (wykonalność, błędy transakcji/współbieżności i luki walidacji PoE2, integracja z `HeadlessWrapper.lua` + `lua-utf8.dll`, przegląd i licencje repozytoriów OSS, macierz ryzyk, wyliczenia skalowalności dla i5-6600 oraz skorygowana kolejność etapów `E00-Win` → `E01` → `E04a` → `E02` → `E03`).
- **Następne polecenie:** Zainstalować Python 3.12 i Git (np. `winget install -e --id Python.Python.3.12 --scope user`), utworzyć `.venv` i zweryfikować bazowe testy na Windowsie: `.\.venv\Scripts\python.exe -m unittest -v`.

### 2026-12-21 • E00-Win — Bootstrap i walidacja E00 na Windows 10
- **Środowisko:** Zainstalowano `Python 3.12.10` (`C:\Users\Piotrek\AppData\Local\Programs\Python\Python312\python.exe`), `py` launcher oraz `Git 2.56.1.windows.2`. Utworzono izolowane środowisko `.venv\` w katalogu projektu.
- **Polecenia i wyniki:**
  - `py -3.12 -m venv .venv` → `OK`
  - `.\.venv\Scripts\python.exe -m unittest -v` → `Ran 3 tests in 5.023s — OK` (`test_empty`, `test_no_duplicates`, `test_resume`)
  - `.\.venv\Scripts\python.exe main.py demo --limit 25` → `25/100` (max `97`), `status` → `25/100`, wznowienie `demo` → `100/100` (max `100`), `status` → `100/100`.
- **Ścieżki dowodów:** `.venv\`, `local\demo-v1.sqlite3`.
- **Otwarte problemy:** Brak lokalnego `luajit` i przypiętego `PathOfBuilding-PoE2` w `vendor/`, brak `local/fixtures/base.xml` i `local/reference.md` oraz brak zainstalowanego GUI *Path of Building Community (PoE2)*.
- **Najbliższy krok:** Rozpocząć realizację `E01` — pobrać i przypiąć rewizję `PathOfBuilding-PoE2` oraz runtime `LuaJIT` + `lua-utf8.dll` w `vendor/`, zbudować mostek w `exilemind/` z komendami `doctor`, `evaluate`, `benchmark`.

### 2026-12-21 • E01 — Mostek Python → LuaJIT → PathOfBuilding-PoE2 (`v0.27.0`)
- **Środowisko i przypięty upstream:** Windows 10 Pro x64 (`i5-6600` 4C/4T, 16 GB RAM), `.venv` Python `3.12.10`, `vendor/pob2` przypięte na oficjalnym tagu `v0.27.0` (`fe64d19f40608af7595d4a737441c7651aa33e2f`, licencja MIT, `git status --porcelain` czysty — zero modyfikacji w kopii upstream). Wykorzystano natywne x64 `vendor/pob2/runtime/lua51.dll` (`LuaJIT 2.1.1784580905`) oraz `lua-utf8.dll` ładowane w izolowanym podprocesie `exilemind/lua_host.py` (`shell=False`, logi PoB2 przekierowane na `stderr`, protokół JSON oddzielony).
- **Zmiany w kodzie i konfiguracji:**
  - Dodano pakiet `exilemind/` (`__init__.py`, `__main__.py`, `paths.py`, `lua_host.py`, `adapter.py`, `doctor.py`, `reference.py`, `benchmark.py`) oraz zewnętrzny mostek `exilemind/lua/pob2_bridge.lua`.
  - Dodano publiczny fixture `tests/fixtures/upstream_poe2_fireball.xml` (Sorceress/Stormweaver lvl 65, `Fireball` + `Controlled Destruction` + `Efficiency I`, 5 przedmiotów, 6 węzłów drzewka `1_0`, 0 ostrzeżeń) oraz pakiet testów `tests/test_e01_pob2.py`.
  - Zaktualizowano `.vscode/tasks.json` (wskazanie `${workspaceFolder}/.venv/Scripts/python.exe` i zadania E01) oraz `README.md`.
- **Polecenia i wyniki:**
  - `.\.venv\Scripts\python.exe -m unittest -v` → `Ran 11 tests in 139.514s — OK` (3 testy kolejki `E00` + 8 testów `E01`: poprawny XML i round-trip eksportu, uszkodzony XML i zły root `<PathOfBuilding>`, wykrycie nieobsługiwanego modyfikatora `status=unsupported`, brakujące metryki serializowane jako `null`, egzekwowanie `timeout`, weryfikacja `reference.md` oraz CLI `doctor`/`evaluate`/`benchmark`).
  - `.\.venv\Scripts\python.exe -m exilemind doctor` → `status=OK` (wykryto również ostrzeżenie o uśpieniu Windows AC po `1800 s` / `30 min`).
  - `.\.venv\Scripts\python.exe -m exilemind evaluate --repeats 3` → `status=OK`, `deterministic=True` (`TotalDPS=177.53`, `CombinedDPS=178.95`, `FullDPS=178.95`, `AverageHit=185.25`, `Speed=0.96`, `ManaCost=49.00`, `ManaRegenRecovery=37.20`, `Life=995`, `Mana=600`, `Spirit=100`, `TotalEHP=819.15`, `PhysicalMaximumHitTaken=1008`).
  - `.\.venv\Scripts\python.exe -m exilemind benchmark --repeats 3 --trials 30` → `repeats=3` (`deterministic=True`), `trials=30` (`ok=30`, `errors=0`), zimny start `wall=6138.205 ms` (`lua_boot=4934.0 ms`), rozkład 30 prób `wall_ms`: **mediana `6584.443 ms`**, **`p95 = 7981.143 ms`** (`min=5540.365 ms`, `max=8801.395 ms`); sam czas ewaluacji w Lua `lua_eval_ms`: **mediana `745.0 ms`**, `p95 = 1198.6 ms`.
- **Ścieżki dowodów:** `local/reports/e01_report.md`, `local/reports/e01_benchmark.json`, `local/GUI_REFERENCE_INSTRUCTIONS.md`.
- **Otwarte problemy / ograniczenia:**
  - Brak `local/reference.md` — zgodnie z protokołem nie podstawiono sztucznych danych z GUI; zapisano dokładną instrukcję odczytu w `local/GUI_REFERENCE_INSTRUCTIONS.md` i pozostawiono weryfikację GUI jako punkt otwarty.
  - Tryb 1 proces/pomiar na `i5-6600` spędza ~85–88% czasu (`~5.0–5.8 s`) na zimnym ładowaniu drzewka i modułów PoB2 — w `E03` przejście na trwały proces roboczy LuaJIT będzie kluczowe.
- **Następne polecenie:** `.\.venv\Scripts\python.exe -m exilemind evaluate` (po opcjonalnym uzupełnieniu `local/reference.md` z GUI PoB2 `v0.27.0`, lub start etapu `E02` — porównanie legalnych zamian supportu ze słownikiem gemów `Gems.lua`).

### 2026-12-21 • E02 — Pierwsza optymalizacja (porównanie zamian pojedynczego slotu supportu)
- **Środowisko i dane źródłowe:** Windows 10 Pro x64, `.venv` Python `3.12.10`, `PoB2 v0.27.0` (`fe64d19f40608af7595d4a737441c7651aa33e2f`, `target_0_1_tree_1_0`), słownik `vendor/pob2/src/Data/Gems.lua` (SHA-256 `918286f74977a1e261994b2e5bb7691b9883b9a74fc06cf2dad4ab97bcb31b77`, `1248` gemów, `573` supporty non-Lineage). Kopia `vendor/pob2` czysta (`git status --porcelain` puste).
- **Zmiany w kodzie:**
  - Dodano `exilemind/gems.py` (`GemCatalog`, `extract_xml_socket_groups`) oraz `exilemind/optimizer.py` (`run_support_optimization`, front Pareto, delty `%` i bezwzględne, eksport CSV/MD/XML i świeży re-import zwycięzcy).
  - Rozszerzono `exilemind/lua/pob2_bridge.lua` i `exilemind/adapter.py` o mutację `replace_support`, walidację unikalności supportów i rodzin (`gemFamily`), zgodności z aktywnym skillem (`calcLib.canGrantedEffectSupportActiveSkill`), wymaganych atrybutów/zasobów oraz wykrywanie nieobsługiwanych efektów supportów (`describeStats` + `skillStatMap`, analogicznie do `GemTooltip.lua`).
  - Dodano komendę CLI `optimize-support` w `exilemind/__main__.py`, testy `tests/test_e02_support_opt.py` oraz zaktualizowano `README.md` i `.vscode/tasks.json`.
- **Polecenia i wyniki:**
  - `.\.venv\Scripts\python.exe -m exilemind optimize-support` → oceniono `11` pozycji (baza `Efficiency I` + `6` legalnych zamian + `4` kontrole negatywne) w `51.107 s` (1 proces = 1 pomiar):
    - Zwycięzca `CombinedDPS`: **`Fire Attunement`** (`224.06 dps`, **`+25.21%`** vs baza `178.95 dps`, `ManaPerSecondCost = 66.12/s`, `+40.82%`), potwierdzony ponownym importem w świeżym procesie (`fresh_reimport_verified = True`).
    - Front niezdominowany Pareto (`max CombinedDPS`, `min ManaPerSecondCost`, `max TotalEHP`): **`Fire Attunement`** (`224.06 dps`, `66.12 mana/s`), **`Considered Casting`** (`206.66 dps`, `64.52 mana/s`), **`Efficiency II`** (`178.95 dps`, `40.25 mana/s` — zdominowało bazowe `Efficiency I` oraz `Elemental Focus` zostało zdominowane przez `Fire Attunement` przez utratę `IgniteDPS`). Wariant `Brutality I` wykazany uczciwie jako strata (`111.16 dps`, `-37.88%`).
    - Odrzucone kontrole negatywne: `Controlled Destruction` (`duplicate_support_gem`), `Abiding Hex` (`incompatible_skill_type`), `Arcane Surge` (`unsupported_effect` — brak `support_arcane_surge_base_duration_ms` w PoB2 `v0.27.0`), `Leap Slam` (`not_a_support_gem`).
  - `.\.venv\Scripts\python.exe -m unittest -v` → `Ran 15 tests in 120.892s — OK` (w tym dodatkowe testy negatywne na `duplicate_support_family` dla `Efficiency I` + `Efficiency II` oraz `unmet_requirements` przy braku `Int`).
- **Ścieżki dowodów:** `local/reports/e02_report.md`, `local/reports/e02_comparison.csv`, `local/reports/e02_winner.xml`, `local/reports/e02_summary.json`.
- **Ograniczenia:** Ceny oznaczone jako `unknown` (brak potwierdzonego budżetu i lokalnego pliku CSV z cenami); pasywna regeneracja many bazy (`37.20/s`) jest niższa niż koszt ciągłego rzucania przy wariantach ofensywnych (`64.5–74.8/s`), co opisano w warunkach utrzymania efektów.
- **Następne polecenie:** `.\.venv\Scripts\python.exe -m exilemind optimize-support` (weryfikacja wyniku w PowerShell) lub rozpoczęcie realizacji `E03` (silnik nocny `local/research.sqlite3`).

### 2026-12-22 • E03 — Silnik nocny (`local/research.sqlite3`, WAL, trwały worker LuaJIT)
- **Środowisko:** Windows 10 Pro x64 (`i5-6600` 4C/4T), `.venv` Python `3.12.10`, `PoB2 v0.27.0` (`fe64d19f40608af7595d4a737441c7651aa33e2f`). Baza demo `local/demo-v1.sqlite3` pozostała odseparowana (`100/100`), kopia `vendor/pob2` czysta.
- **Zmiany w kodzie:**
  - Dodano tryb demona JSONL (`--daemon`, prefiks `EXILEMIND_JSONL:`, logi na `stderr`) w `exilemind/lua/pob2_bridge.lua` i `exilemind/lua_host.py`.
  - Dodano `exilemind/worker.py` (`PersistentPoB2Worker` z wątkiem drenującym `stderr`, auto-recyklingiem co 250 ocen i dowodem izolacji `verify_aba_isolation`).
  - Dodano `exilemind/db.py` (`ResearchDatabase` na `local/research.sqlite3` w trybie `WAL`: tabele `runs`, `jobs`, `results`, `evidence`, kanoniczny SHA-256 `canonical_key`, krótkie transakcje dzierżaw, max 2 retry dla błędów przejściowych `timeout`/`error`, 0 retry dla `invalid`/`unsupported`).
  - Dodano `exilemind/win_runtime.py` (`PreventWindowsSleep` przez `SetThreadExecutionState`, `OfflineNetworkGuard` blokujący gniazda sieciowe, pliki `research.pid.json` i `research.stop`, `spawn_detached_console`) oraz skrypt `start_night_run.cmd`.
  - Dodano `exilemind/runner.py` (`NightRunner`) i komendy CLI `run`, `status`, `stop`, `resume`, `report` (`raport`) w `exilemind/__main__.py`, testy `tests/test_e03_night_runner.py` oraz zaktualizowano `README.md` i `.vscode/tasks.json`.
- **Polecenia i wyniki:**
  - Dowód izolacji `A → B → A`: `passed=True` (`0` rozbieżności we wszystkich 50 metrykach między świeżymi procesami a trwałym workerem, przyspieszenie `9.68×`: `7729 ms → 724 ms`).
  - `.\.venv\Scripts\python.exe -m unittest -v` → `Ran 20 tests in 155.083s — OK` (w tym testy z symulowanym zegarem `FakeClock` na limit budżetu, odejmowanie zużytego czasu przy `resume`, brak powtarzania pomiarów po wyczerpaniu kolejki `exhausted` na budżecie `28800 s`, odzyskiwanie wygasłych dzierżaw po awarii, limity retry, blokadę sieci `OfflineNetworkGuard` oraz żywy cykl CLI).
  - Rzeczywista próba `60 s` na `local/research.sqlite3` (`RUN-20261221T231948Z-S42`):
    - Start `run --budget-seconds 60` → równoległy `status` w trakcie pracy (`state=RUNNING`, `PID=8312 alive=True`) → łagodny `stop` (`waited=0.61s`, `state=STOPPED` przy `22.41s / 60.00s`) → `resume` pozostałych `37.59s` → zakończenie o `60.17s / 60.00s` (`state=COMPLETED`) → `report`.
    - W ciągu `60.17 s` oceniono **`117` unikatowych kandydatów** (`done=35`, `unsupported=24`, `invalid=58`, `failed=0`), odkrywając **`G1S2:Elemental Penetration`** (`CombinedDPS = 234.76 dps`, **`+31.19%`** względem bazy `178.95 dps` przy zachowaniu `Efficiency I` i kosztu many `46.96/s`!).
- **Ścieżki dowodów:** `local/research.sqlite3`, `local/reports/e03_night_report.md`, `local/reports/e03_night_results.csv`, `local/reports/e03_best.xml`.
- **Niewykonane kontrole Windows (zgodnie z `PROMPTS.md` 03 nie uruchamiano długich prób w sesji):**
  1. Fizyczne zamknięcie okna edytora VS Code podczas trwającej próby `10 min` uruchomionej przez `.\.venv\Scripts\python.exe -m exilemind run --budget-seconds 600 --spawn-window` (lub `start_night_run.cmd 600`).
  2. Docelowa 8-godzinna sesja nocna (`28800 s`): `.\.venv\Scripts\python.exe -m exilemind run --budget-seconds 28800 --spawn-window` (weryfikacja braku przejścia komputera w stan uśpienia powyżej 30-minutowego progu `STANDBYIDLE AC = 1800 s` pod aktywnym `SetThreadExecutionState`).
- **Następne polecenie:** `.\.venv\Scripts\python.exe -m exilemind status` (lub próba 10-minutowa poza VS Code: `.\.venv\Scripts\python.exe -m exilemind run --budget-seconds 600 --spawn-window`).

### 2026-12-22 • Repozytorium Git i publikacja na GitHub (`karno13/ExileMind`)
- **Zmiany:** Na prośbę użytkownika usunięto zakaz publikacji projektu z `AGENTS.md`, skonfigurowano autora commitów (`karno13 <287625720+karno13@users.noreply.github.com>`), zainicjalizowano lokalne repozytorium Git na gałęzi `main` i podpięto zdalne `origin` (`https://github.com/karno13/ExileMind.git`).
- **Wyniki:** Utworzono początkowy commit `280622d` (41 plików źródłowych, testów i dokumentacji) i wypchnięto gałąź `main` do `https://github.com/karno13/ExileMind` (`main -> origin/main`). Katalogi `local/`, `.venv/`, `vendor/`, `__pycache__/` oraz pliki `.env*` i `*.sqlite*` pozostały wykluczone przez `.gitignore` (brak sekretów i prywatnych eksportów w historii Git).
- **Ograniczenia:** Świeży klon repozytorium z GitHuba wymaga lokalnego odtworzenia `.venv` (Python 3.12) oraz pobrania przypiętego `PathOfBuilding-PoE2 v0.27.0` + runtime `LuaJIT` do `vendor/pob2` przed uruchomieniem komend `exilemind` (`doctor` weryfikuje kompletność środowiska).
- **Następne polecenie:** `git status` (lub `.\.venv\Scripts\python.exe -m exilemind doctor` przy weryfikacji środowiska).

### 2026-12-22 • E04A — Knowledge Database (`local/knowledge.sqlite3`, FTS5, CLI `knowledge`, zakładka Panelu)
- **Środowisko:** Windows 10 Pro x64 (`i5-6600` 4C/4T), `.venv` Python `3.12.10`, SQLite `3.49.1` (`WAL` + `ENABLE_FTS5`), przypięte `vendor/pob2` `v0.27.0` (`fe64d19f40608af7595d4a737441c7651aa33e2f`, `git status --porcelain` czysty). Bazy `local/research.sqlite3` i `local/demo-v1.sqlite3` pozostały nienaruszone.
- **Zmiany w kodzie i dokumentacji:**
  - Dodano zewnętrzny ekstraktor LuaJIT `exilemind/lua/pob2_knowledge_dump.lua` (wykonywany przez `exilemind/lua_host.py`, zero modyfikacji w `vendor/pob2`), który ewaluuje natywnie moduły `HeadlessWrapper.lua`, `ItemClass`, `PassiveTreeClass`, `ConfigOptions.lua` i `ModParser` (`ModCache`) do strumieniowych plików JSON/JSONL.
  - Dodano pakiet `exilemind/knowledge/` (`__init__.py`, `schema.py`, `db.py`, `inventory.py`, `importers.py`, `validator.py`, `cli.py`) realizujący migracje `v1`–`v3` z weryfikacją SHA-256, indeks pełnotekstowy `entities_fts` (`FTS5` z `O(1)` indeksowaniem po `rowid` i rankingiem `BM25`), 5 modułowych etapów transakcyjnych pod `OfflineNetworkGuard`, wersjonowanie i historię zmian `entity_history`, wznawianie `--resume-snapshot` oraz rozróżnienie relacji `direct` (`confidence=1.0`) i `inferred` (`confidence<1.0`).
  - Rozszerzono `exilemind/__main__.py` o grupę 8 komend `knowledge {inventory,import,status,validate,search,inspect,relations,diff}` z czytelnym wyjściem i flagą `--json`, oraz `.vscode/tasks.json` o zadania E04A.
  - Rozbudowano panel lokalny (`exilemind/panel.py`, `panel.html`, `panel.js`, `panel.css`) o zakładkę **Knowledge Base** z nieblokującym importem w tle (`/knowledge/import`), podglądem 29 kategorii, wersji źródeł, błędów, pokrycia, wyszukiwarką FTS5, inspektorem encji, nawigacją po relacjach i historią zmian (przy pełnym zachowaniu zakładki **Optymalizacja** i polityki CSP `'self'`).
  - Dodano testy `tests/test_e04a_knowledge.py` oraz dokumentację `docs/KNOWLEDGE_ARCHITECTURE.md`, `docs/KNOWLEDGE_SOURCES.md`, `docs/KNOWLEDGE_COVERAGE.md`, `docs/E04A_REPORT.md`; zaktualizowano `README.md` i `docs/ROADMAP.md`.
- **Polecenia i wyniki:**
  - `.\.venv\Scripts\python.exe -m exilemind knowledge import` → zaimportowano **`22 780` encji w `29/29` kategoriach** (`complete=18 658` / `81.91%`, `partial/legacy=4 122`) i **`116 837` relacji** (`direct=114 392`, `inferred=2 445`) ze `120` plików źródłowych w **`22.39 s`** (`local/knowledge.sqlite3` = `159 358 976 B` / `151.98 MiB`).
  - Ponowny `knowledge import` w świeżym procesie LuaJIT → **`17.50 s`**, `added=0, modified=0, removed=0, unchanged=22 780` (100% idempotentności i braku duplikatów).
  - `.\.venv\Scripts\python.exe -m exilemind knowledge validate` → `status=OK`, **`8/8` kontroli zaliczonych** (w tym benchmark FTS5: mediana `0.831 ms`, `p95 = 1.33 ms`).
  - `node --check exilemind/panel.js` → `OK` (kod wyjścia `0`).
  - `.\.venv\Scripts\python.exe -m unittest -v` → **`Ran 30 tests in 170.196s — OK`**.
- **Ograniczenia:** Dane odzwierciedlają wyłącznie lokalny `PoB2 v0.27.0` (`poe2_pob_target_0_1_tree_1_0`, brak potwierdzonego numeru patcha klienta GGG, `11` pustych plików-placeholderów unikatów/modyfikatorów w upstreamie, częściowe pokrycie `SkillStatMap`/`ModParser` dla części nowych mechanik PoE2, pozostałości PoE1 w `Bosses.lua`/`Pantheons.lua`, brak cen rynkowych i liczbowych wag losowania afiksów).
- **Następne polecenie:** `.\.venv\Scripts\python.exe -m exilemind knowledge status` (lub uruchomienie panelu z zakładką Knowledge Base: `.\.venv\Scripts\python.exe -m exilemind.panel`).

## 2026-12-22 • Zasada synchronizacji GitHub

Dodano w AGENTS.md sprawdzanie aktualności przed pracą oraz commit, push i potwierdzenie zgodności po każdym zadaniu, ze stałą zgodą użytkownika na publikację zmian zadania.
Weryfikacja: katalog nie ma `.git`; status i remote zwracają `not a git repository`. Zmiany pozostają lokalne. Sprawdzono zapis reguł; kod aplikacji bez zmian, testów aplikacji nie uruchamiano.
Następny krok: odtworzyć checkout https://github.com/karno13/ExileMind.git z zachowaniem lokalnych plików, porównać zmiany i opublikować dokumentację.
Publikacja zasad na GitHubie potwierdzona: commit 891157f8e1b81e31c20c314dec535cbc4192ceae. Lokalny git clone zablokowany: brak połączenia z github.com:443; katalog nadal bez .git. Następny krok: odtworzenie checkoutu po przywróceniu sieci.

## 2026-12-22 • Odtworzenie lokalnego repozytorium Git

Odtworzono metadane `.git` w istniejącym katalogu bez nadpisywania plików roboczych. Pobrano historię z `https://github.com/karno13/ExileMind.git`, ustawiono `main` i śledzenie `origin/main` na bazie commita `b4c34abb87b8bbcc44625cd2b5c65798245387ff`.
Porównanie wszystkich śledzonych plików wykazało wyłącznie wcześniejszą lokalną różnicę w `STATE.md`; zachowano ją. Kod, testy, konfiguracja i pozostała dokumentacja są zgodne ze zdalną bazą. Nie ma śledzonych plików w `local/`, `.venv/` ani `vendor/`.
Kontrole: `git diff --name-status`, `git diff --check`, sprawdzenie gałęzi i remote. Testów aplikacji nie uruchamiano, ponieważ zmiana obejmuje metadane Git i dokumentację; lokalny katalog nie zawiera `.venv/` ani `vendor/`. Dostęp sieciowy Git działa poza piaskownicą.
Następne polecenie w PowerShell: `git status --short --branch`. Odtworzenie środowiska Python i PoB2 pozostaje osobnym zadaniem; Git nie odtwarza lokalnych danych.
## 2026-12-22 • Odtworzenie środowiska Python i PoB2

- Środowisko: Windows 11 `10.0.26300` x64. Launcher `py -3.12` nie znalazł instalacji; pobrano oficjalny pakiet Python Software Foundation `python 3.12.10` z `https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg` do `vendor/python312/` (licencja `tools/LICENSE.txt`, podpis `python.exe`: Valid / Python Software Foundation). SHA-256 pakietu: `0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8`.
- Utworzono `.venv/` przez PowerShell: `.\vendor\python312\tools\python.exe -m venv --without-pip .venv`. Projekt korzysta z biblioteki standardowej; pip nie został zainstalowany. Nie zmieniano PATH, globalnej polityki PowerShell ani instalacji użytkownika.
- Sklonowano oficjalne `https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git` do `vendor/pob2/`: tag `v0.27.0`, commit `fe64d19f40608af7595d4a737441c7651aa33e2f`, licencja MIT i informacje zależności w upstream `LICENSE.md`, kopia Git czysta. Runtime był już obecny w przypiętym repozytorium. Dodatkowo porównano SHA-256 obu bibliotek z oficjalnym archiwum wydania `PathOfBuildingCommunity-PoE2-Portable.zip`: zgodność dla `lua51.dll` i `lua-utf8.dll`.
- Kontrole: `.\.venv\Scripts\python.exe -m unittest -v` → `Ran 30 tests in 299.420s`, `OK`, kod 0. `.\.venv\Scripts\python.exe -m exilemind doctor --json` → `overall_status=ok`, Python `3.12.10` 64-bit w `.venv`, LuaJIT `2.1.1784580905` x64, PoB2 `0.27.0`, `lua_utf8_loaded=true`, ping `5911 ms`. Pierwszy ping przekroczył limit 25 s; końcowa diagnostyka i testy integracyjne przeszły bez zmiany limitów.
- Ograniczenia: nie odtworzono prywatnych eksportów, danych badań ani produkcyjnej bazy wiedzy; testy korzystały z publicznego fixture i tymczasowych baz. Brak ręcznego porównania z GUI i próby po zamknięciu edytora. `vendor/`, `.venv/` i `local/` pozostają poza Git. Kod aplikacji bez zmian.
- Następne polecenie w PowerShell: `.\.venv\Scripts\python.exe -m exilemind knowledge import` — utworzenie lokalnej bazy wiedzy z odtworzonego PoB2.
