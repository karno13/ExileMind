# ExileMind • start w VS Code

## Panel PoB2

Panel otwiera [Moje postacie](docs/E05A.md). Przy zapisanej postaci kliknij **＋ Importuj**. Wybierz XML lub wklej kod PoB2 albo publiczny link do buildu. Kliknij **Importuj postać** lub **Dodaj wersję do wybranej**. Obsługiwane formaty to `https://pobb.in/ID`, `https://poe.ninja/poe2/pob/ID` i `https://poe2db.tw/pob/ID`. Wklej adres bez parametrów. Import linku wymaga internetu. Po wklejeniu adresu profilu poe.ninja otwórz go z panelu. Jeśli postać ma eksport Path of Building, zastąp adres kodem PoB2. Zapisana wersja działa lokalnie i nie aktualizuje się automatycznie.

Po imporcie wybierz wersję i główną grupę, następnie **Zoptymalizuj**. Panel przez kilka minut wykonuje lokalne pomiary na kopii. Sprawdza do czterech kandydatów z bazy wiedzy dla każdego z maksymalnie pięciu aktywnych supportów. Ranking pojedynczych zamian uwzględnia Combined DPS. Kolumny many i efektywnego zdrowia pokazują skutki uboczne. Cena, dostępność gemów i preferencje budżetu nie są sprawdzane. Oryginał pozostaje bez zmian. W **Przeglądzie** możesz filtrować zamiany według wzrostu DPS lub kosztu many. **Statystyki** zawierają szczegóły pomiaru, a **Porównania i ustawienia** pozwalają porównać wersje, pobrać XML i zarządzać postacią.

PoB2 ponownie importuje najlepszy wariant każdego slotu, w tym bazę, jeśli wygrała. Tryb automatyczny dopuszcza pominięte efekty obecne w bazie i odrzuca nowe braki. Sprawdź listę pominiętych efektów przed zmianą w grze. Podpowiedzi sprzętu i alternatywne ścieżki do 10 punktów nie mają zmierzonego zysku. Nowa analiza oznacza poprzedni ranking jako nieaktualny.

Otwórz `start_panel.cmd` lub uruchom w PowerShell z katalogu projektu

```powershell
.\.venv\Scripts\python.exe -m exilemind.panel
```

Panel otwiera http://127.0.0.1:8765/ i odświeża stan co 3 sekundy.
Nowa sesja używa domyślnego XML i ustawień CLI. Pauza czeka na bezpieczne
zatrzymanie silnika. Wznów dotyczy ostatniej sesji. Zapisz raport aktualizuje
pliki w `local/reports/panel/`. Log uruchomień znajduje się w `local/panel.log`.
Zamknięcie karty pozostawia obliczenia w toku. Ctrl+C w oknie panelu kończy
serwer. Aby zatrzymać obliczenia, użyj przycisku Pauza.

Lokalne laboratorium buildów PoE 2 | wersja 0.1 | Windows, Python 3.11+

**Dzisiaj działa:**
- **E00:** izolowana testowa kolejka SQLite (`main.py`) z zapisem po każdym zadaniu.
- **E01:** lokalny mostek `Python → LuaJIT (lua51.dll) → PathOfBuilding-PoE2` (`v0.27.0`, commit `fe64d19f40608af7595d4a737441c7651aa33e2f` w `vendor/pob2`) z komendami CLI `doctor`, `evaluate` i `benchmark`.
- **E02:** deterministyczny słownik `Data/Gems.lua` (`1248` gemów) i porównanie legalnych zamian pojedynczego slotu supportu (`optimize-support`) z detekcją duplikatów (`gemFamily`), niespełnionych wymagań i nieobsługiwanych efektów PoB2, frontem Pareto, eksportem CSV/Markdown/XML oraz kontrolnym re-importem zwycięzcy.
- **E03:** autonomiczny silnik nocny w `local/research.sqlite3` (`WAL`, oddzielony od bazy demo) z komendami `run`, `status`, `stop`, `resume`, `report` (`raport`), trwałym workerem LuaJIT (zweryfikowanym testem `A → B → A`), strażnikiem offline oraz blokadą uśpienia systemu Windows (`SetThreadExecutionState`).
- **E04A:** lokalna baza wiedzy Path of Exile 2 / PoB2 w `local/knowledge.sqlite3` (`WAL` + `FTS5`, oddzielona od bazy eksperymentów): `22 780` encji w `29` kategoriach i `116 837` relacji grafowych (`direct` vs `inferred`), wersjonowanie i historia zmian (`diff`), 8 komend CLI `knowledge` oraz zakładka **Knowledge Base** w panelu lokalnym z nieblokującym importem w tle.
- **E08:** lokalny panel sterowania na `http://127.0.0.1:8765/` z zakładkami **Optymalizacja** oraz **Knowledge Base**.

Brak wywołań sieciowych i brak płatnych API podczas obliczeń.

## Pierwsze kroki (Windows PowerShell)

Projekt używa izolowanego środowiska `.venv\` (bez konieczności zmiany globalnej `ExecutionPolicy` w PowerShell — wywołujemy bezpośrednio `.\.venv\Scripts\python.exe`):

```powershell
# Utworzenie środowiska (jednorazowo)
py -3.12 -m venv .venv

# Pobranie przypiętej wersji PathOfBuilding-PoE2 v0.27.0 do vendor/pob2 (jednorazowo)
git clone --branch v0.27.0 --depth 1 https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git vendor/pob2

# Pełny zestaw testów jednostkowych i integracyjnych (E00 + E01)
.\.venv\Scripts\python.exe -m unittest -v
```

## Komendy E01 (PowerShell)

```powershell
# 1. Diagnostyka środowiska Windows, binariów LuaJIT/lua-utf8.dll i mostka PoB2
.\.venv\Scripts\python.exe -m exilemind doctor
.\.venv\Scripts\python.exe -m exilemind doctor --json

# 2. Ocena jednego buildu XML (3 izolowane powtórzenia + weryfikacja determinizmu i porównanie z local/reference.md)
#    Domyślnie czyta local/fixtures/base.xml, a gdy go brak — publiczny fixture tests/fixtures/upstream_poe2_fireball.xml
.\.venv\Scripts\python.exe -m exilemind evaluate --repeats 3
.\.venv\Scripts\python.exe -m exilemind evaluate --xml tests/fixtures/upstream_poe2_fireball.xml --scenario boss_sustained --json

# 3. Benchmark (3 powtórzenia kontrolne + 30 prób z pomiarem czasu startu, mediany i p95 -> raport w local/reports/)
.\.venv\Scripts\python.exe -m exilemind benchmark --repeats 3 --trials 30

# 4. E02 — Porównanie zamian jednego slotu supportu (zamrożona reszta buildu, CSV + raport + eksport i re-import zwycięzcy)
.\.venv\Scripts\python.exe -m exilemind optimize-support
.\.venv\Scripts\python.exe -m exilemind optimize-support --skill-group 1 --slot-index 3 --candidates "Considered Casting,Rapid Casting I,Fire Attunement,Elemental Focus,Efficiency II,Brutality I"
```

## Silnik nocny E03 (`local/research.sqlite3`, PowerShell)

Silnik nocny działa całkowicie offline (z aktywnym `OfflineNetworkGuard`), nie modyfikuje ustawień zasilania Windows (utrzymuje wybudzenie wątkiem roboczym przez `SetThreadExecutionState` wyłącznie na czas pracy procesu) i używa oddzielnej bazy produkcyjnej `local/research.sqlite3`:

```powershell
# 1. Krótka próba 60 s w bieżącym terminalu
.\.venv\Scripts\python.exe -m exilemind run --budget-seconds 60

# 2. Podgląd stanu kolejki, PID, zużytego czasu i aktualnego lidera (można wywołać z drugiego okna PowerShell)
.\.venv\Scripts\python.exe -m exilemind status

# 3. Łagodne zatrzymanie po dokończeniu bieżącego pomiaru, wznowienie pozostałego budżetu i raport
.\.venv\Scripts\python.exe -m exilemind stop
.\.venv\Scripts\python.exe -m exilemind resume
.\.venv\Scripts\python.exe -m exilemind report

# 4. Próba kontrolna 10 minut (600 s) w osobnym oknie terminala Windows poza VS Code
.\.venv\Scripts\python.exe -m exilemind run --budget-seconds 600 --spawn-window
# (lub bezpośrednio z Eksploratora / cmd.exe poza VS Code: start_night_run.cmd 600)

# 5. Docelowa sesja nocna 8 godzin (28800 s wg config/profile.json) w osobnym terminalu Windows
.\.venv\Scripts\python.exe -m exilemind run --budget-seconds 28800 --spawn-window
```

## Baza wiedzy E04A (`local/knowledge.sqlite3`, PowerShell)

Baza wiedzy działa w 100% lokalnie (z `OfflineNetworkGuard`), przechowuje surowe oraz znormalizowane dane z `vendor/pob2` (`v0.27.0`), indeks pełnotekstowy SQLite FTS5, graf relacji (`direct` / `inferred`) oraz historię różnic między migawkami:

```powershell
# 1. Audyt i inwentaryzacja plików źródłowych oraz kategorii w vendor/pob2
.\.venv\Scripts\python.exe -m exilemind knowledge inventory
.\.venv\Scripts\python.exe -m exilemind knowledge inventory --json

# 2. Import / odświeżenie pełnej bazy wiedzy w local/knowledge.sqlite3 (idempotentny i wznawialny)
.\.venv\Scripts\python.exe -m exilemind knowledge import

# 3. Status kategorii, wersji źródeł, pokrycia i rozmiaru bazy + pełna walidacja integralności
.\.venv\Scripts\python.exe -m exilemind knowledge status
.\.venv\Scripts\python.exe -m exilemind knowledge validate

# 4. Wyszukiwanie FTS5, inspekcja szczegółów encji, graf relacji oraz historia zmian (diff)
.\.venv\Scripts\python.exe -m exilemind knowledge search "Fireball"
.\.venv\Scripts\python.exe -m exilemind knowledge inspect "Fireball"
.\.venv\Scripts\python.exe -m exilemind knowledge relations "Fireball"
.\.venv\Scripts\python.exe -m exilemind knowledge diff
```

## Komendy demo kolejki E00 (PowerShell)

```powershell
.\.venv\Scripts\python.exe main.py demo --limit 25
.\.venv\Scripts\python.exe main.py status
.\.venv\Scripts\python.exe main.py demo
.\.venv\Scripts\python.exe main.py status
```

## Przygotowanie i weryfikacja pomiaru z GUI (`local/reference.md`)

1. Jeśli masz własny build w PoB2 (`v0.27.0`), zapisz jego kopię XML w `local/fixtures/base.xml` (bez nazwy konta i cookies).
2. Gdy `local/reference.md` nie istnieje, polecenie `evaluate` generuje dokładną instrukcję krok po kroku w `local/GUI_REFERENCE_INSTRUCTIONS.md` (wskazującą wersję GUI, główną grupę umiejętności i dokładne pola lewego panelu odpowiadające metrykom `mainOutput`) oraz pozostawia punkt zgodności z GUI jawnie otwarty.
3. Po wpisaniu wartości odczytanych z GUI do `local/reference.md` ponowne uruchomienie `.\.venv\Scripts\python.exe -m exilemind evaluate` automatycznie sprawdzi zgodność w granicach zaokrągleń wyświetlania PoB2.

## Mapa projektu

- [Audyt początkowy](INITIAL_AUDIT.md) — niezależna analiza wykonalności, ryzyk i skalowalności.
- [Wizja](docs/VISION.md) i [profil startowy](config/profile.json) określają cel optymalizacji.
- [Architektura](docs/ARCHITECTURE.md) opisuje kontrakt adaptera i docelowe moduły.
- [Architektura bazy wiedzy](docs/KNOWLEDGE_ARCHITECTURE.md), [Źródła wiedzy](docs/KNOWLEDGE_SOURCES.md), [Pokrycie danych](docs/KNOWLEDGE_COVERAGE.md) oraz [Raport E04A](docs/E04A_REPORT.md) dokumentują warstwę wiedzy `local/knowledge.sqlite3`.
- [Roadmapa](docs/ROADMAP.md) i [Prompty](PROMPTS.md) prowadzą przez kolejne etapy (`E00`–`E08`).
- [Protokół badań](docs/RESEARCH_PROTOCOL.md) określa rygor dowodowy.
- [Stan prac](STATE.md) dokumentuje wyniki i otwarte punkty między sesjami.
- [Instrukcje](AGENTS.md) definiują nieprzekraczalne granice projektu.

Pliki w `local/`, `.venv/` oraz `vendor/` są wykluczone z Git.
