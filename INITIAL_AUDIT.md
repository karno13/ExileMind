# ExileMind — Niezależny Audyt Techniczny i Architektoniczny (`INITIAL_AUDIT.md`)

**Data audytu:** 2026-12-21  
**Rola:** Główny Inżynier Projektu (*Principal Systems & Simulation Engineer*)  
**Zakres:** Pełny przegląd dokumentacji (`AGENTS.md`, `README.md`, `STATE.md`, `PROMPTS.md`, `docs/*.md`), konfiguracji (`config/profile.json`, `.vscode/tasks.json`, `.gitignore`), kodu prototypu (`main.py`, `test_main.py`), środowiska lokalnego Windows oraz ekosystemu open-source *Path of Building 2* (`PoB2`).

---

## Streszczenie wykonawcze (Executive Verdict)

Projekt **ExileMind** ma ponadprzeciętnie zdyscyplinowany fundament metodologiczny (`docs/RESEARCH_PROTOCOL.md`, `AGENTS.md`): oddziela dane syntetyczne od pomiarów PoB2 i obserwacji w grze, wymusza testowanie hipotez `baza / A / B / A+B`, odrzuca halucynacje LLM w pętli obliczeniowej i stawia na lokalną reprodukowalność.

Jednocześnie **między obecnym prototypem (`E00`), dokumentacją architektury a docelową wizją („samodzielne odkrywanie nowych buildów PoE2 pod budżet 3 Divine”)** istnieje kilka krytycznych luk inżynierskich, które bez korekty zablokują projekt na etapach `E01`, `E03` oraz `E05–E07`:

1. **Środowisko docelowe Windows jest obecnie puste pod kątem narzędzi deweloperskich:** na maszynie nie ma zainstalowanego interpretera Python (jedynie zaślepka Microsoft Store `WindowsApps\python.exe`), brak `git`, `luajit` oraz aplikacji GUI *Path of Building Community (PoE2)*. Testy `E00` wykonano wcześniej na Linuxie — na docelowym Windowsie nie mogły jeszcze zostać uruchomione.
2. **Konfiguracja zasilania Windows zatrzyma nocne obliczenia po 30 minutach:** aktywny plan zasilania ma ustawiony limit uśpienia na zasilaniu sieciowym (`STANDBYIDLE AC = 0x708` = **1800 s / 30 min**), podczas gdy `config/profile.json` zakłada `runtime_seconds: 28800` (8 godzin).
3. **Model „1 proces na pomiar” nie skaluje się do optymalizacji ewolucyjnej na posiadanym CPU (`Intel Core i5-6600`, 4C/4T):** zimny start PoB2 w LuaJIT trwa ~1–2 s (~20 tys. ocen w 8 h). Przejście na pulę **3 trwałych procesów roboczych LuaJIT (persistent JSONL workers)** zwiększy przepustowość **30×–100×** (do **1.4–4.3 mln ocen w 8 h**).
4. **Cel „samodzielnego odkrywania zupełnie nowych buildów od zera” jest nierealistyczny bez warstwy szkieletów archetypów i solvera ograniczeń:** przestrzeń kombinatoryczna PoE2 przekracza $10^{60}$ stanów, ma ogromną „martwą strefę zerowego gradientu” i sztywne więzy specyficzne dla PoE2 (globalny limit 1 kopii każdego Support Gemu na całą postać, budżet `Spirit` zależny od `Weapon Set 1/2`, wykładniczy koszt many).
5. **PoB2 jest statycznym arkuszem kalkulacyjnym, a nie symulatorem czasowo-przestrzennym walki:** nie mierzy szybkości czyszczenia map (`mapping` — głównego celu w `profile.json`!), pokrycia AoE, czasu animacji ani realnego uptime'u warunkowych efektów i Meta-gemów.

**Werdykt:** Projekt jest **w pełni wykonalny i bardzo wartościowy** jako **autonomiczny lokalny optymalizator wariantów, weryfikator hipotez synergii i eksplorator szkieletów buildów**, pod warunkiem doprecyzowania kontraktu PoB2, dodania walidatora więzów PoE2, przeprojektowania kolejności `E02/E04` i zabezpieczenia procesu nocnego przed uśpieniem systemu Windows.

---

## 1. Ocena wykonalności technicznej

| Obszar projektu | Ocena wykonalności | Uzasadnienie inżynierskie |
|---|---|---|
| **Lokalna praca offline bez płatnych API i bez AI w pętli** | **Wysoka (100%)** | Python + SQLite + lokalny `LuaJIT` z przypiętym kodem `PathOfBuilding-PoE2` działają całkowicie autonomicznie po zamknięciu VS Code. AI jest potrzebne wyłącznie w sesji inżynierskiej (pisanie kodu, poranna interpretacja raportów). |
| **Mostek Python → LuaJIT → Headless PoB2 (`E01`)** | **Wysoka (90%)** | `HeadlessWrapper.lua` istnieje w upstreamie PoB2 i działa w ich CI (`busted --lua=luajit`). Wymaga jedynie rozwiązania binarnej zależności `lua-utf8.dll` na Windows oraz ścisłego mapowania pól GUI ↔ `mainOutput`. |
| **Optymalizacja lokalna wokół istniejącej bazy (`E02`, częściowo `E06`)** | **Wysoka (95%)** | Zamiana support gemów, porównanie unikatów/przedmiotów w slocie, lokalna realokacja pasywek i testy ablacyjne wokół działającego `base.xml` mają dobrze zdefiniowany gradient i dają natychmiastową, weryfikowalną wartość dla gracza. |
| **Wielogodzinny silnik nocny (`E03`)** | **Wysoka po korekcie (85%)** | SQLite + dzierżawy / koordynator są solidne, ale na Windows 10 wymagają jawnego blokowania uśpienia wątkiem roboczym (`SetThreadExecutionState`) oraz odłączenia procesu od drzewa procesów VS Code (`DETACHED_PROCESS` / osobny terminal). |
| **Automatyczny graf synergii (`E05`)** | **Średnia / Warunkowa (55%)** | Część relacji w PoB2 ma czyste tagi i flagi (`ModParser.lua`, `SkillStatMap.lua`), ale wiele unikatowych mechanik PoE2 jest zaszytych imperatywnie w kodzie Lua lub nieobsługiwanych przez PoB2. Graf wygeneruje hipotezy do testu `A/B/A+B`, ale wymaga ostrego filtrowania fałszywych pętli. |
| **Wycena budżetu `3 Divine` (`VISION.md`, `E07`)** | **Niska w obecnym kształcie (35%)** | Unikaty i waluty da się wycenić z okresowo pobieranych publicznych snapshotów rynku (offline CSV/JSON), ale **przedmioty rzadkie (Rare items)** nie mają stałych cen katalogowych — wymagają modelu kosztu craftingu lub tierowanych szablonów budżetowych. |
| **Samodzielne odkrywanie *nowych* buildów od zera (`E07+`)** | **Niska od zera (20%) / Średnio-wysoka z szkieletami (70%)** | Ewolucja startująca z losowych kombinacji utknie w nielegalnych/martwych postaciach. Odkrywanie nieoczywistych kombinacji jest możliwe dopiero po wprowadzeniu **parametrycznych szkieletów archetypów (Archetype Templates)** i operatorów mutacji zachowujących spójność drzewka oraz budżet atrybutów/Spiritu. |

---

## 2. Błędy i braki w architekturze oraz istniejącym kodzie

### 2.1. Błędy i usterki w obecnym kodzie (`E00`)

1. **Nieprawidłowe zarządzanie transakcjami `sqlite3` w `main.py` (linie 12–27):**
   - `sqlite3.connect(path)` jest wywoływane z domyślnym `isolation_level=""`, a następnie wewnątrz menedżera kontekstu `with db:` wykonywane jest ręczne `db.execute("BEGIN IMMEDIATE")`.
   - Dokumentacja Pythona wprost odradza mieszanie niejawnego zarządzania transakcjami (`isolation_level=""`) z ręcznymi komendami `BEGIN`: w Pythonie 3.12+ po wcześniejszym niezacommitowanym DML rzuca to `sqlite3.OperationalError: cannot start a transaction within a transaction`. Przy jawnych transakcjach `BEGIN IMMEDIATE` należy ustawić `isolation_level=None` (lub `autocommit=True` w Pythonie 3.12+).
   - Brak `PRAGMA journal_mode=WAL;` oraz `PRAGMA busy_timeout=5000;` — przy próbie odczytu `status` z drugiego terminala podczas intensywnego zapisu baza w domyślnym trybie `DELETE` może rzucać `database is locked`.
2. **Ryzyko dziedziczenia uchwytów plików na Windowsie (`WinError 32`):**
   - W przyszłym `E01/E03` proces Pythona trzymający otwarte połączenie SQLite będzie uruchamiał procesy potomne `luajit.exe`. W systemie Windows należy bezwzględnie pilnować `close_fds=True` (domyślne w `subprocess.Popen` bez przekierowań niestandardowych deskryptorów) oraz jawnego zamykania procesów potomnych przed sprzątaniem katalogów tymczasowych w `unittest`.
3. **Sztywne odwołanie do `"command": "python"` w `.vscode/tasks.json`:**
   - `AGENTS.md` nakazuje izolację w `.venv/`, tymczasem `.vscode/tasks.json` wywołuje globalne `python`. Na maszynach Windows bez globalnego wpisu PATH (lub z włączonym App Execution Alias Microsoft Store, jak na tym komputerze) zadania VS Code kończą się natychmiastowym błędem. Powinny wskazywać `${workspaceFolder}/.venv/Scripts/python.exe` (z fallbackiem w skrypcie pomocniczym).

### 2.2. Luki i sprzeczności w `docs/ARCHITECTURE.md`, `docs/RESEARCH_PROTOCOL.md` i `config/profile.json`

1. **Nierozstrzygnięty model współbieżności (Single-Writer Coordinator vs Lease Polling):**
   - `docs/ARCHITECTURE.md` (linia 20) stwierdza jednocześnie: *„Jeden koordynator zapisuje do SQLite”* oraz opisuje mechanizm *„terminu dzierżawy”* (leases) na rekordach `jobs`, podczas gdy `config/profile.json` zawiera `"workers": 1` (sugerując skalowanie do $N$ workerów).
   - **Diagnoza:** Jeśli wielu workerów niezależnie odpytuje i aktualizuje SQLite, nie ma „jednego koordynatora zapisującego do SQLite”. Jeśli zapisuje tylko jeden koordynator, dzierżawy czasowe między workerami w SQLite są zbędnym narzutem I/O — wystarczy atomowe oznaczenie zadań jako `in_flight` dla danego `run_id` na wypadek awarii całego koordynatora, a dystrybucja do $N$ procesów LuaJIT powinna iść przez kolejki w pamięci Pythona (`Queue` / `asyncio` + `stdin/stdout` pipes).
2. **Brak modelu proxy dla celu `mapping` („Ślepota optymalizatora na cel nr 1”):**
   - `config/profile.json` definiuje `"goals": ["mapping", "survival", "sustained_boss_damage"]`.
   - `docs/RESEARCH_PROTOCOL.md` (pkt 3) słusznie zakazuje: *„Nie wyprowadzaj szybkości map z DPS”*.
   - **Luka:** Ani architektura, ani protokół nie definiują, **skąd** silnik ma wziąć metrykę dla `mapping`! Bez jawnej funkcji zastępczej (np. wektora cech: `movement_speed`, `attack_or_cast_time`, `aoe_radius / projectile_count / chain_pierce`, `mana_sustain_on_pack`, `time_to_kill_rare_pack`) front Pareto w `E06/E07` będzie optymalizował wyłącznie boss DPS i EHP, ignorując cel `mapping`.
3. **Brak specyfikacji specyficznych więzów mechanicznych Path of Exile 2 w `Validator`:**
   - **Globalny limit 1 egzemplarza każdego Support Gemu na całą postać:** W PoE2 (inaczej niż w PoE1) nie wolno użyć tego samego supportu w dwóch różnych umiejętnościach (chyba że unikat/pasywka jawnie znosi limit). Lokalna podmiana supportu w głównym skillu (`E02`) musi skanować **wszystkie** grupy gniazd w `base.xml`!
   - **Rezerwacja `Spirit` zależna od `Weapon Set 1` / `Weapon Set 2`:** Berła (`Sceptres`) dają bazowy Spirit tylko w aktywnym zestawie broni, a supporty podpięte pod aury/Heraldy/Meta-gemy posiadają mnożniki rezerwacji Spiritu. Brak osobnej walidacji `SpiritUnreserved_Set1 >= 0` i `SpiritUnreserved_Set2 >= 0` wygeneruje buildy, którym gra automatycznie wyłącza aury w trakcie walki.
   - **Wykładniczy koszt many i atrybuty z węzłów drzewka (+5 Any Attribute):** W PoE2 modyfikatory `+X to Level of All Skills` drastycznie podnoszą koszt many/s. Bez twardego warunku `net_mana_recovery >= effective_mana_cost_per_sec * sustain_factor` (osobno na bossie bez flasków `On Kill`!) optymalizator zawsze wybierze maksymalny poziom gemu, tworząc postać niegrywalną po 2 sekundach walki.
4. **Niedookreślony sposób reprezentacji i aplikowania mutacji (`XML Mutation` vs `In-Memory Lua API`):**
   - `ARCHITECTURE.md` zakłada przekazywanie `hash XML` i `listy zmian`. Brakuje decyzji, czy kanoniczną formą zmiany jest:
     - **(A) Algebraiczna operacja na modelu domenowym w Pythonie → serializacja do kanonicznego XML PoB2**, czy
     - **(B) Mutacja tabel wewnątrz Lua (`skillsTab`, `itemsTab`, `spec`)**.
   - **Rekomendacja:** Kanonicznym artefaktem powinien być **znormalizowany XML budowany/modyfikowany deterministycznie po stronie Pythona** (lub delta aplikowana w Lua z obowiązkowym eksportem kontrolnym `SaveDB` dla finalistów), ponieważ surowy XML z PoB2 zawiera szum UI (aktywną zakładkę, pozycję widoku drzewka, historię undo, dane konta), który psuje hashowanie deduplikacyjne w tabeli `jobs`.
5. **Brak modułu sanityzacji zakładki `Config` (`Anti-PoB-Warrior Guard`):**
   - Importowany `base.xml` często ma zaznaczone optymistyczne checkboxy (np. maksymalny `Shock`, `Tailwind`, `Power/Frenzy/Endurance Charges`, `Enemy is Intimidated/Unnerved`, `Recently Killed`). Jeśli `Adapter` nie będzie wymuszał wystandaryzowanych profili scenariuszy (`mapping_clean`, `pinnacle_boss_sustained`, `burst_window`) poprzez jawne nadpisanie `configTab.input`, porównania między dwoma różnymi bazami w `E07` będą bezwartościowe.
6. **Brak jakiegokolwiek komponentu wyceny w `ROADMAP.md` mimo wymogu budżetowego w `VISION.md`:**
   - Budżet `3 Divine` i kategoria raportu *„najtańsza z wycenionych propozycji”* wiszą w próżni — żaden etap `E00–E08` nie buduje importera ani walidatora cen.

---

## 3. Ocena możliwości integracji z Path of Building 2

Integracja z `PathOfBuildingCommunity/PathOfBuilding-PoE2` jest **w pełni możliwa i stanowi jedyny wiarygodny fundament obliczeniowy**, ale wiąże się z pięcioma konkretnymi wymaganiami technicznymi na systemie Windows:

### 3.1. Jak działa `HeadlessWrapper.lua` w PoB2
- Skrypt `src/HeadlessWrapper.lua` tworzy zaślepki (stuby) silnika graficznego (`SimpleGraphic`, funkcje rysowania okien, kursorów, schowka i subskrypcji UI), a następnie wywołuje `Launch.lua` w trybie bezokienkowym.
- Udostępnia globalne funkcje pomocnicze `newBuild()`, `loadBuildFromXML(xmlText, name)` oraz `loadBuildFromJSON(getItemsJSON, getPassiveSkillsJSON)`, udostępniając obiekt `build` (`main.modes["BUILD"]`).
- Przeliczenie i odczyt statystyk odbywa się przez `build.calcsTab:BuildOutput()` oraz odczyt tabeli `build.calcsTab.mainOutput` (i struktur szczegółowych `build.calcsTab.calcsEnv`).

### 3.2. Krytyczne pułapki integracyjne na Windows (do rozwiązania w `E01`)

1. **Problem binariów `LuaJIT` + `lua-utf8.dll` + `zlib`:**
   - Kod PoB2 ładuje natywny moduł C `lua-utf8` (`require("lua-utf8")` m.in. w `Modules/Common.lua`).
   - Oficjalny instalator desktopowy PoB2 na Windows zawiera `Path of Building.exe` (aplikację GUI), `lua51.dll` oraz natywne biblioteki pomocnicze (`lua-utf8.dll`, `zlib1.dll`), ale **nie dostarcza konsolowego pliku `luajit.exe`**. Z kolei goły `luajit.exe` pobrany osobno nie posiada `lua-utf8.dll`, a na maszynie Piotra **nie ma kompilatora C/C++ (`MSVC` / `MinGW`)**.
   - **Rozwiązanie bez kompilatora:** Umieścić w `vendor/` konsolowy interpreter `luajit.exe` (LuaJIT 2.1 x64 zgodny ABI z `lua51.dll`) oraz zlinkować `package.cpath` z prekompilowanym `lua-utf8.dll` z oficjalnego wydania PoB2 (lub użyć koła Pythona `lupa` z preloadem czystego fallbacku / `lua-utf8.dll`), weryfikując sumy SHA256 wszystkich binariów.
2. **Wymóg katalogu roboczego (`cwd = <pob2_root>/src`):**
   - `HeadlessWrapper.lua` i `Launch.lua` używają ścieżek względnych (`Modules/...`, `Classes/...`, `Data/...`). Adapter Pythona musi uruchamiać `subprocess.Popen(..., cwd=pob2_src_dir, shell=False)`.
3. **Rozbieżność między `mainOutput` a widokiem GUI:**
   - W GUI użytkownik widzi DPS dla konkretnie wybranej w lewym panelu grupy (`mainSocketGroup`), aktywnego gemu (`activeSkillIndex`) oraz pod-części umiejętności (`skillPart`, np. *Projectile* vs *Explosion* albo *Single Arrow* vs *Shotgun*).
   - `FullDPS` w `mainOutput` wynosi `0` lub pomija skille, jeśli w XML poszczególne grupy nie mają atrybutu `includeInFullDPS="true"`.
   - Kontrakt adaptera w `ARCHITECTURE.md` musi jawnie przyjmować i zwracać: `mainSocketGroup`, `activeSkillName`, `skillPartName`, `includeInFullDPS` oraz dokładne nazwy kluczy `mainOutput` (np. `TotalDPS`, `CombinedDPS`, `TotalDotDPS`, `AverageHit`, `ManaCost`, `ManaRegenRecovery`, `Life`, `EnergyShield`, `SpiritUnreserved`, `PhysicalMaximumHitTaken`, `ElementalMaximumHitTaken`, `ChaosMaximumHitTaken`).
4. **Wycieki stanu globalnego (`State Bleed`) między kolejnymi ocenami w jednym procesie:**
   - PoB2 intensywnie korzysta ze zmiennych globalnych i `GlobalCache`. Przed przejściem na trwały proces roboczy test `Build_A → Build_B → Build_A` musi dawać **bitowo identyczne** (co do `1e-9`) wartości wszystkich metryk jak świeży proces `Build_A`. Ponadto worker powinien podlegać automatycznemu recyklingowi (restartowi procesu) co np. `300` ocen, aby wyeliminować fragmentację i limit pamięci GC LuaJIT.
5. **Granice wiarygodności samego silnika PoB2 (czego PoB2 nie wie):**
   - Brak wiarygodnego modelu częstości wyzwalania *Meta-gemów* (`Cast on Shock / Freeze / Critical / Minion Death`).
   - Brak symulacji mechanik przestrzennych i sekwencyjnych PoE2 (np. uderzanie w *Tempest Bell*, okienka *Combo*, czas przeładowania bełtów kuszy, opóźnienia detonacji, kary do prędkości ruchu podczas ataku/rzucania zaklęć).
   - Częściowe lub opóźnione wsparcie nowych unikatów i pasywek po dużych patchach PoE2 (linie modyfikatorów koloru czerwonego w PoB2 = *unsupported mod*). **Kluczowy wniosek dla E01/E02:** Adapter musi skanować sparsowane przedmioty/gemy w Lua pod kątem nierozpoznanych linii modyfikatorów (`modList == nil` / `extra` mods) i zwracać je w polu `warnings` / statusie `unsupported`!

---

## 4. Przegląd repozytoriów Open Source do wykorzystania

Zgodnie z `AGENTS.md` sprawdzono źródła, architekturę oraz **kompatybilność licencyjną** (izolacja w `vendor/` i `.venv/`):

| Repozytorium / Pakiet | Licencja | Przydatność dla ExileMind | Rekomendowany sposób użycia |
|---|---|---|---|
| **[`PathOfBuildingCommunity/PathOfBuilding-PoE2`](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2)** | **MIT** | **Krytyczna (`E01`–`E07`)** — silnik obliczeniowy `HeadlessWrapper.lua`, testy `spec/` oraz kompletne ustrukturyzowane bazy `src/Data/*.lua` (gemy, unikaty, bazy, drzewko). | Przypiąć konkretny commit/tag w `vendor/pob2/`. Użyć `src/Data/` jako **pierwszego i głównego źródła dla Importera (`E04`)**, zamiast pisać kruche scrapery WWW! |
| **[`grindinggear/poe2-skilltree-export`](https://github.com/grindinggear/poe2-skilltree-export)** | **MIT / GGG Export** | **Wysoka (`E04`, `E06`)** — oficjalny JSON drzewka pasywnego PoE2 (współrzędne, sąsiedztwo węzłów, grupy, atrybuty). | Pobrać przypięty snapshot JSON do `vendor/` / `local/snapshots/` do szybkich algorytmów grafowych w Pythonie (spójność drzewka, najkrótsze ścieżki między Keystone/Notable). |
| **[`repoe-fork/repoe` (dane PoE2)](https://github.com/repoe-fork/repoe)** | **MIT** | **Wysoka (`E04`, `E05`)** — wyekstrahowane z plików gry statyczne pliki JSON z tagami gemów, wagami afiksów i wewnętrznymi statystykami. | Uzupełniające źródło offline (szczególnie wagi modyfikatorów do oceny trudności uzyskania rzadkich przedmiotów w budżecie `3 Divine`). |
| **[`JoeMarsh/Pathofexile2BuildEngine`](https://github.com/JoeMarsh/Pathofexile2BuildEngine)** | **Apache-2.0** | **Średnio-wysoka (referencja `E01`, `E06`)** — istniejący optymalizator ewolucyjny spięty z Headless PoB2 i wieloma rdzeniami CPU. | Przeanalizować sposób komunikacji z LuaJIT, obsługę budżetu Spirit/Deflection oraz operatory mutacji. Licencja Apache-2.0 pozwala na legalne zaczerpnięcie wzorców z zachowaniem `NOTICE`, choć własny czysty mostek będzie lżejszy. |
| **[`lifan-builds/poe2brain`](https://github.com/lifan-builds/poe2brain)** | **GPL-3.0-only + Sec. 7** | **Tylko referencja architektoniczna (`UWAGA LICENCYJNA!`)** — rozbudowany silnik CLI/MCP wokół Headless PoB2 z automatycznym bootstrapem `luautf8` na Windows. | **NIE KOPIOWAĆ KODU i NIE VENDOROWAĆ** (wirusowa licencja GPL-3.0-only z dodatkowymi wymogami atrybucji w Sec. 7). Traktować wyłącznie jako dowód wykonalności (clean-room study) dla zero-compiler setupu DLL na Windows. |
| **[`Kvan7/Exiled-Exchange-2`](https://github.com/Kvan7/Exiled-Exchange-2)** | **MIT** | **Średnia (`E04`, wycena)** — słowniki mapowań statystyk i identyfikatorów przedmiotów handlowych PoE2. | Pomocnicze słowniki mapowania nazw modyfikatorów przy imporcie lokalnych tabel cenowych CSV. |
| **Pakiety Python: `lupa` (MIT), `networkx` (BSD-3)** | **MIT / BSD-3** | **Opcjonalne przyspieszenie w `.venv/`** — `lupa` dostarcza gotowe binarne koła (`wheels`) dla Windows x64 z wbudowanym LuaJIT 2.1; `networkx` przyspiesza operacje na grafie drzewka i synergii. | Rozważyć w `E01` (`lupa` vs zewnętrzny `luajit.exe`) oraz w `E05/E06` (`networkx`), przy zachowaniu zasady, że rdzeń `E00–E03` działa na czystej bibliotece standardowej Pythona. |

---

## 5. Audyt lokalnego środowiska i dostępnych narzędzi

Przeprowadzono bezpośrednią inspekcję stacji roboczej użytkownika (wyłącznie odczyt, bez modyfikacji systemu):

### 5.1. Parametry sprzętowe i systemowe
- **System operacyjny:** Microsoft Windows 10 Pro, wersja `10.0.19045` (64-bit).
- **Procesor (CPU):** `Intel(R) Core(TM) i5-6600 CPU @ 3.30GHz` — **4 rdzenie fizyczne / 4 wątki logiczne** (architektura Skylake, brak Hyper-Threadingu).
- **Pamięć RAM:** `16 GB` (`16 722 848 KB` widoczne, ok. `3.1 GB` wolnej fizycznej pamięci RAM w chwili badania).
- **Przestrzeń dyskowa:** Dysk `C:\` ma **284.1 GB** wolnego miejsca; dysk `D:\` ma **931.3 GB** wolnego miejsca (brak jakichkolwiek ograniczeń dyskowych dla snapshotów, baz SQLite i logów).
- **Zainstalowana gra:** Wykryto instalację Steam *Path of Exile 2* (`C:\Program Files (x86)\Steam\steamapps\common\Path of Exile 2`) — zgodnie z `AGENTS.md` pozostaje całkowicie poza zakresem ingerencji narzędzia.

### 5.2. Dostępność wymaganych narzędzi CLI i aplikacji

| Narzędzie / Komponent | Status na maszynie | Szczegóły diagnostyczne | Wpływ na projekt |
|---|---|---|---|
| **`winget`** | **DOSTĘPNY** | `C:\Users\Piotrek\AppData\Local\Microsoft\WindowsApps\winget.exe` | Umożliwia czysty, oficjalny bootstrap brakujących narzędzi w 2 minuty. |
| **`python` / `py` / `pip`** | **BRAK (BLOKER)** | `python.exe` w `WindowsApps` to jedynie alias Microsoft Store zwracający błąd `nie znaleziono Python` (exit code `1`). Brak `py` i `pip`. | **Blokuje uruchomienie testów `E00` i jakichkolwiek skryptów na tym komputerze.** |
| **`git` i repozytorium `.git`** | **BRAK** | Brak binarki `git` w systemie; folder projektu to rozpakowane archiwum `ExileMind.zip` bez `.git`. | Utrudnia klonowanie i przypinanie rewizji `PathOfBuilding-PoE2` oraz kontrolę zmian lokalnych. |
| **`luajit` / `lua`** | **BRAK (BLOKER E01)** | Brak interpretera LuaJIT w `PATH` i typowych katalogach. | Wymagane dostarczenie binarki LuaJIT 2.1 x64 (np. do `vendor/luajit/`) w `E01`. |
| **Kompilator C/C++ (`cl`/`gcc`/Rust)** | **BRAK** | Brak Visual Studio Build Tools, MinGW i Cargo. | **Ważny wniosek projektowy:** Wszystkie zależności w `.venv/` i `vendor/` muszą używać prekompilowanych binariów (`wheels` / `.dll` / `.exe`), zero kompilacji ze źródeł C! |
| **Path of Building Community (PoE2) GUI** | **BRAK (BLOKER E01)** | Brak instalacji w `%APPDATA%`, `%LOCALAPPDATA%`, `%PROGRAMDATA%`, `Documents` i rejestrze. Brak `local/fixtures/base.xml` i `local/reference.md`. | Brak lokalnego GUI do ręcznego odczytu wartości referencyjnych wymaganych przez `RESEARCH_PROTOCOL.md` pkt 2. |
| **Polityka PowerShell (`ExecutionPolicy`)** | **`Undefined` (= `Restricted`)** | Wszystkie zakresy mają `Undefined`, co na Windows 10 blokuje wykonywanie skryptów `.ps1` (w tym `Activate.ps1` z `.venv`). | Zgodnie z `AGENTS.md` nie zmieniamy polityki globalnej — wszystkie komendy wywołujemy bezpośrednio przez `.venv\Scripts\python.exe` lub `.cmd`. |
| **Ustawienia zasilania (Sleep AC)** | **`30 minut` (`0x708` s)** | Plan *Zrównoważony*, `STANDBYIDLE` na zasilaniu AC = `1800 s` (30 min). | **Przerwie każdą 8-godzinną sesję nocną (`E03`) po 30 minutach bezczynności użytkownika!** |

---

## 6. Największe ryzyka techniczne (Macierz Ryzyk)

| ID | Ryzyko techniczne | Prawdop. | Skutek | Strategia mitygacji (konkretne działanie inżynierskie) |
|---|---|---|---|---|
| **R1** | **Prawo Goodharta w PoB2 („PoB Warrior Optimization”)** — optymalizator maksymalizuje papierowy DPS przez nierealistyczne flagi `Config`, zerową regenerację many lub przekroczenie `max_active_buttons: 2`. | Bardzo wysokie | Krytyczny (fałszywe odkrycia) | Wprowadzić sztywny `ScenarioSanitizer` nadpisujący `ConfigTab` dla każdego scenariusza (`mapping`, `boss_sustained`, `burst`), twardy walidator `net_mana_sustain` oraz licznik aktywnych przycisków przed oceną wyniku. |
| **R2** | **Eksplozja kombinatoryczna i rozspójnienie drzewka pasywnego (`E06–E07`)** — losowe mutacje dają 99%+ nielegalnych lub martwych postaci. | Bardzo wysokie | Wysoki (zmarnowane noce CPU) | Zastąpić ślepe mutacje węzłów operatorami grafowymi na grafie `poe2-skilltree-export` (dodawanie/usuwanie całych gałęzi do *Notables/Keystones* najkrótszą ścieżką + automatyczne łatanie brakujących atrybutów na węzłach `+5 Attribute`) oraz dwupoziomowym pre-filtrem w Pythonie. |
| **R3** | **Uśpienie komputera Windows po 30 min (`STANDBYIDLE = 0x708`) lub zamknięcie procesów razem z VS Code (`E03`).** | Pewne (100% obecnie) | Wysoki (brak trybu nocnego) | W procesie Runnera użyć standardowego Win32 API `ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS \| ES_SYSTEM_REQUIRED)` (nie modyfikuje ustawień systemu — działa tylko dopóki żyje proces obliczeniowy!) oraz startować silnik w odłączonym procesie konsoli. |
| **R4** | **Błędy ABI `LuaJIT` + `lua-utf8.dll` na Windows lub wycieki `GlobalCache` w trwałym workerze (`E01/E03`).** | Wysokie | Wysoki | Zbudować komendę `doctor` weryfikującą ładowanie `lua-utf8` i sumy SHA256 w `vendor/`; wymusić test determinizmu `A → B → A` oraz automatyczny restart procesu workera LuaJIT co `300` ocen. |
| **R5** | **Niewidoczne dla PoB2 ograniczenia PoE2 (czerwone modyfikatory, Meta-gemy, Spirit per Weapon Set, animacje).** | Wysokie | Średnio-wysoki | Wyciągać z PoB2 listę nieobsługiwanych modyfikatorów (`unsupported`), prowadzić jawną czarną listę mechanik (`exclusions.json`), walidować Spirit dla obu Weapon Setów i nigdy nie mieszać wyników `experimental/unsupported` z głównym rankingiem Pareto. |
| **R6** | **Częste patche PoE2 / aktualizacje PoB2 unieważniające bazę wyników i ceny.** | Wysokie | Średni | Każdy rekord w `runs`, `jobs` i `results` wiązać kluczem złożonym `(pob_commit_sha, game_version, scenario_version, canonical_build_hash)`. Nigdy nie aktualizować `vendor/pob2` automatycznie w tle. |

---

## 7. Skalowalność silnika symulacji (obliczenia dla `Core i5-6600`, 4C/4T, 16 GB RAM)

Przeanalizowano wydajność na konkretnym sprzęcie użytkownika (`4 fizyczne rdzenie Skylake @ 3.30 GHz`, brak HT, `16 GB RAM`, budżet sesji nocnej `28 800 s` = 8 godzin):

### 7.1. Porównanie trzech architektur wykonawczych

| Architektura mostka PoB2 | Czas 1 oceny (est.) | Przepustowość (1 worker) | Przepustowość (3 workery na 4C CPU) | Wynik w 8 godzin (`28 800 s`) | Zużycie RAM |
|---|---|---|---|---|---|
| **Wariant A: 1 proces `luajit.exe` na pomiar** (*punkt startowy `E01`*) | `900 – 2 000 ms` (dominuje `CreateProcess` + ładowanie `Data/*.lua`) | `0.5 – 1.1 ocen/s` | `1.5 – 3.0 ocen/s` | **~15 000 – 85 000 ocen** | `< 400 MB` |
| **Wariant B: Pula trwałych procesów `luajit.exe` (IPC `stdin/stdout` JSONL) + pełny `loadBuildFromXML`** (*docelowy dla `E03–E07`*) | `20 – 55 ms` | `18 – 50 ocen/s` | `50 – 140 ocen/s` | **~1 400 000 – 4 000 000 ocen** | `~0.9 – 1.3 GB` |
| **Wariant C: Trwały worker + szybka mutacja delta w Lua (np. podmiana gemu/węzła bez pełnego parsowania XML)** | `6 – 18 ms` | `55 – 160 ocen/s` | `150 – 420 ocen/s` | **~4 300 000 – 12 000 000 ocen** | `~0.9 – 1.4 GB` |

### 7.2. Wnioski dotyczące skalowalności na tej maszynie
1. **Optymalna alokacja rdzeni na `i5-6600` (4C/4T):**
   - W `config/profile.json` domyślne `"workers": 1` jest bezpieczne podczas pracy dziennej przy komputerze, ale w trybie nocnym marnuje **75% mocy obliczeniowej CPU**.
   - Optymalne ustawienie nocne dla `i5-6600` to **`workers = 3`** z priorytetem procesu `BELOW_NORMAL_PRIORITY_CLASS` (3 rdzenie dla LuaJIT, 1 rdzeń dla koordynatora Pythona, pre-filtra grafowego, SQLite WAL i systemu Windows). Przy `16 GB RAM` narzut pamięciowy 3 workerów (~250 MB każdy) jest znikomy, o ile przed sesją nocną zamknięte są pamięciożerne karty przeglądarki (obecnie wolne było ~3.1 GB RAM).
2. **Skalowalność warstwy zapisu SQLite:**
   - Przy 150–400 ocenach/s pojedynczy `COMMIT` po każdym zadaniu w trybie `journal_mode=DELETE` stanie się wąskim gardłem dyskowym (`fsync` storm).
   - Zastosowanie **Single-Writer Coordinator + `PRAGMA journal_mode=WAL` + `PRAGMA synchronous=NORMAL` + mikro-batching transakcji (commit co `25` wyników lub co `500 ms`)** eliminuje wąskie gardło I/O do zera, chroni dysk SSD i ogranicza maksymalną utratę postępu przy nagłym odcięciu zasilania do ułamka sekundy.
3. **Skalowalność algorytmiczna (ważniejsza niż surowe wywołania/s):**
   - Nawet **4 miliony ocen w noc** to zaledwie ułamek przestrzeni pełnego buildu, ale **ogromna liczba**, jeśli zastosujemy **kaskadowe sito (Funnel Evaluation)**:
     1. **Poziom 0 (Python Constraint Pre-Filter, `< 0.05 ms`):** sprawdzenie unikalności supportów, tagów gemów, spójności grafu drzewka, zgrubnej sumy atrybutów i Spiritu — odrzuca ~80–90% nielegalnych kandydatów bez dotykania LuaJIT.
     2. **Poziom 1 (Szybka ocena 1 scenariusza `boss_sustained` w trwałym workerze, `~20 ms`):** odrzuca warianty ewidentnie zdominowane (np. spadek DPS > 20% i spadek EHP) lub z ujemnym bilansem many/odporności.
     3. **Poziom 2 (Pełna ocena wieloscenariuszowa `mapping` + `boss_sustained` + `burst`, `~60 ms`):** tylko dla górnych ~5–10% obiecujących kandydatów.
     4. **Poziom 3 (Izolowana weryfikacja w świeżym procesie z wyeksportowanego XML, `~1.5 s`):** wyłącznie dla finalistów frontu Pareto (zgodnie z `RESEARCH_PROTOCOL.md` pkt 7).

---

## 8. Proponowane usprawnienia i korekta kolejności etapów (`ROADMAP.md`)

Obecna filozofia roadmapy (małe, weryfikowalne kroki z twardymi kryteriami ukończenia) jest wzorowa, ale **kolejność etapów `E00`–`E08` zawiera trzy tarcia architektoniczne**, które warto skorygować przed startem kodowania:

### 8.1. Kluczowe usprawnienia architektoniczne
1. **Dodanie etapu zerowego na Windows (`E00-Win Bootstrap`):** instalacja Pythona 3.12, Gita i PoB2 GUI przez `winget`, utworzenie `.venv/`, inicjalizacja lokalnego repozytorium `git init` oraz uruchomienie i zaliczenie istniejących testów `E00` na Windowsie.
2. **Wyciągnięcie lekkiego parsera danych PoB2 (`Gems.lua` / podstawowe tagi i wymagania) PRZED `E02`:**
   - W obecnej roadmapie `E02` (*Porównanie supportów — wykryj duplikaty, niespełnione wymagania*) występuje **dwa etapy przed** `E04` (*Baza wiedzy — importer gemów*). Bez słownika gemów z `vendor/pob2/src/Data/Gems.lua` walidator w `E02` musiałby zgadywać listę legalnych supportów.
3. **Wprowadzenie `ScenarioSanitizer` i `PoE2ConstraintValidator` (Spirit Set 1/2, Unique Support Rule, Mana Sustain, Button Count) już w `E02`.**
4. **Włączenie Trwałego Workera LuaJIT (`Persistent JSONL Worker` z testem `A→B→A` i auto-recyklingiem) oraz blokady uśpienia `SetThreadExecutionState` w `E03`:** bez tego sesje nocne po `E03` albo usną po 30 minutach, albo będą 50× wolniejsze niż pozwala sprzęt.
5. **Zdefiniowanie jawnego modelu proxy dla `mapping` oraz lokalnego snapshotu cen unikatów/szablonów rzadkich przedmiotów przed `E06/E07`.**

### 8.2. Rekomendowana, skorygowana kolejność etapów

| Nowa kolejność | Etap | Zakres i korekta względem obecnego `docs/ROADMAP.md` |
|---|---|---|
| **Krok 1** | **`E00-Win`** *(Nowy, krótki)* | Bootstrap Windows (`Python 3.12`, `Git`, `PoB2 GUI` przez `winget`), lokalny `.venv`, `git init`, naprawa transakcji/WAL i ścieżek `.vscode/tasks.json`, zielone `unittest -v` na Windowsie + przygotowanie `local/fixtures/base.xml` i `local/reference.md`. |
| **Krok 2** | **`E01`** *(Dopracowany)* | Przypięcie `PathOfBuilding-PoE2` + binariów `LuaJIT 2.1` i `lua-utf8.dll` w `vendor/` (weryfikacja SHA256, zero kompilatora C). Mostek Python → Lua, detekcja nieobsługiwanych modyfikatorów (`unsupported`), `ScenarioSanitizer`, komendy `doctor`, `evaluate`, `benchmark`, zgodność 1:1 z GUI. |
| **Krok 3** | **`E04a` → `E02`** *(Korekta kolejności!)* | Najpierw lekki, deterministyczny importer `Gems.lua` z przypiętego `vendor/pob2` (`E04a`), a zaraz po nim porównanie i pełny ranking legalnych zamian supportu (`E02`) z walidacją globalnej unikalności supportów PoE2, Spiritu i many. |
| **Krok 4** | **`E03`** *(Rozszerzony o Windows Power & Persistent Worker)* | Silnik nocny w `exilemind/` z `local/research.sqlite3` (WAL + Single-Writer Coordinator), `SetThreadExecutionState` przeciw uśpieniu po 30 min, pula `1..3` trwałych workerów LuaJIT (po przejściu testu `A→B→A`) z recyklingiem procesu co 300 ocen. |
| **Krok 5** | **`E04b`** | Rozszerzenie bazy wiedzy offline o unikaty, pasywki (`src/Data/` + oficjalny `poe2-skilltree-export` JSON), wykrywanie różnic między wersjami PoB2 oraz opcjonalny offline'owy importer snapshotu cen CSV/JSON (unikaty/waluty + szablony kosztowe Rare items). |
| **Krok 6** | **`E05`** | Graf producentów/odbiorców efektów na ustrukturyzowanych danych `E04`, generowanie i rygorystyczne obalanie hipotez w schemacie `Baza / A / B / A+B`. |
| **Krok 7** | **`E06`** | Wielokryterialny optymalizator (Pareto: `boss_sustained`, `mapping_proxy`, `survival_max_hit`, `cost`) z operatorami grafowymi zachowującymi spójność drzewka pasywnego i kaskadowym pre-filtrem, porównany uczciwie z losowaniem na 3 seedach (`42, 43, 44`). |
| **Krok 8** | **`E07`** | Eksplorator szkieletów archetypów z minimum 2 baz zgodnie z `config/profile.json` (`<= 2` aktywne przyciski, brak minionów i pułapek), pełny pakiet raportowy i protokół krótkiego testu weryfikacyjnego w grze. |
| **Krok 9** | **`E08`** | Lekki panel na `127.0.0.1` sterujący tym samym silnikiem CLI/SQLite (rozważenie czy prosty TUI w terminalu / statyczny raport HTML z auto-odświeżaniem nie wystarczy wcześniej przy zerowym koszcie utrzymania). |

---

## 9. Raport z uruchomienia istniejących testów (`E00`)

Podjęto próbę wykonania istniejącego zestawu testów zgodnie z `README.md` i `AGENTS.md`:

- **Wykonane polecenie (PowerShell):**
  ```powershell
  python -m unittest -v
  ```
  oraz próba awaryjna przez launcher Windows:
  ```powershell
  py -3 -m unittest -v
  ```
- **Rzeczywisty wynik z systemu:**
  - `python` trafił w systemową zaślepkę `C:\Users\Piotrek\AppData\Local\Microsoft\WindowsApps\python.exe` i zakończył się kodem wyjścia `1` oraz komunikatem:
    `nie znaleziono Python; uruchom bez argumentów, aby zainstalować`
  - `py` nie występuje w systemie (`NOT FOUND`).
- **Inspekcja statyczna `test_main.py` i `main.py`:**
  - Zestaw w `test_main.py` zawiera 3 testy jednostkowe (`test_resume`, `test_no_duplicates`, `test_empty`).
  - Logika arytmetyczna `(i * 37) % 101` dla `i in 1..2` zwraca wartości `37` i `74` (`max = 74`), a dla pełnego zakresu `1..100` osiąga maksimum `100` dla `i = 30` (`(30 * 37) % 101 = 1110 % 101 = 100`). Asercje w `test_main.py` — `(2, 100, 74)` oraz `(100, 100, 100)` — są matematycznie spójne.
  - Zgodnie z zasadą `AGENTS.md` (*„Nie wstawiaj wyniku zastępczego w razie awarii. Brak danych oznacza unknown. Nie oznaczaj etapu jako ukończonego bez dowodów”*): status uruchomienia testów na docelowym środowisku Windows oznaczono jako **`BLOCKED (brak zainstalowanego interpretera Python w systemie Windows)`**.

---

## 10. Plan działania „Dzień 1” dla Architekta (Checklista Bootstrapu przed `E01`)

Po zatwierdzeniu niniejszego audytu, przed rozpoczęciem właściwego `E01`, rekomenduję wykonanie kontrolowanego bootstrapu narzędzi za pomocą obecnego w systemie `winget` (w zwykłym terminalu PowerShell):

```powershell
# 1. Instalacja oficjalnego Pythona 3.12 oraz Gita (bez zmiany globalnej ExecutionPolicy)
winget install -e --id Python.Python.3.12 --scope user
winget install -e --id Git.Git --scope user

# 2. Instalacja Path of Building Community (PoE2) do ustalenia bazy referencyjnej GUI
winget search "Path of Building"
# (lub pobranie oficjalnego instalatora/portable z GitHub Releases: PathOfBuildingCommunity/PathOfBuilding-PoE2)

# 3. Po restarcie terminala — utworzenie izolowanego .venv w katalogu projektu i weryfikacja E00 na Windows:
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -m unittest -v
```
