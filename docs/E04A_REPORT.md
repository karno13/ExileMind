# Raport Wdrożeniowy Etapu E04A — Knowledge Database (`docs/E04A_REPORT.md`)

**Data wykonania:** `2026-12-22`  
**Środowisko:** Windows 10 Pro x64 (`10.0.19045`), Intel Core i5-6600 (4C/4T @ 3.30 GHz), 16 GB RAM, `.venv` Python `3.12.10`, SQLite `3.49.1` (`WAL` + `ENABLE_FTS5`)  
**Źródło danych:** `vendor/pob2` (`PathOfBuilding-PoE2 v0.27.0`, commit `fe64d19f40608af7595d4a737441c7651aa33e2f`, `git status --porcelain` czysty)  
**Baza docelowa:** `local/knowledge.sqlite3` (odseparowana fizycznie i logicznie od `local/research.sqlite3` oraz `local/demo-v1.sqlite3`)

---

## 1. Streszczenie wyników wdrożenia

Zaprojektowano, zaimplementowano i zwalidowano lokalną bazę wiedzy strukturalnej **ExileMind Knowledge Database (`E04A`)** działającą w 100% offline (pod nadzorem `OfflineNetworkGuard`), bez płatnych API i bez wywołań LLM w runtime:

- **Liczba zaimportowanych encji (`entities`):** **`22 780`** aktywnych rekordów w **`29 / 29`** kategoriach (`18 658` ze statusem `complete` = `81.91%`, `4 122` jawnie oznaczonych jako `partial`, `unparsed_in_pob2` lub `legacy_carryover`).
- **Liczba relacji grafowych (`entity_relations`):** **`116 837`** krawędzi w **`16`** typach relacji:
  - **`114 392`** relacji bezpośrednio potwierdzonych strukturą danych PoB2 (`origin_kind = 'direct'`, `confidence = 1.00`),
  - **`2 445`** relacji wywnioskowanych regułowo z flag/opisów nieparsowanych modyfikatorów (`origin_kind = 'inferred'`, `confidence = 0.75–0.90`).
- **Zarejestrowane pliki źródłowe (`knowledge_sources`):** **`120`** plików z weryfikowanymi sumami SHA-256 (`manifest_sha256 = 037f36f97b794b0880bdece28c8e09fa16131c4b92f705814069749a12c6393b`).
- **Czas pełnego importu od zera:** **`22 392.7 ms` (`22.39 s`)** na procesorze `i5-6600`.
- **Czas ponownego importu (idempotentność w świeżym procesie LuaJIT):** **`17 498.3 ms` (`17.50 s`)** — w tym `lua_boot_ms = 3 206 ms`, `lua_dump_ms = 7 420 ms` oraz zapis/weryfikacja SQLite `~5.98 s`, przy wyniku **`added = 0`, `modified = 0`, `removed = 0`, `unchanged = 22 780`** (100% determinizmu między procesami).
- **Rozmiar bazy `local/knowledge.sqlite3`:** **`159 358 976` bajtów (`151.98 MiB` / `159.36 MB`)** (zawiera znormalizowane JSON-y, surowe dane źródłowe `raw_json`, tabelę atrybutów, 116,8 tys. relacji oraz pełny indeks FTS5).
- **Wydajność wyszukiwania FTS5:** zapytanie `"Fireball"` zwraca aktywny gem `Fireball` na 1. miejscu w **`1.13 ms`** (mediana benchmarku 6 zapytań walidatora `< 2 ms`, `p95 < 5 ms`).

---

## 2. Dokładne liczby rekordów według kategorii (`29` kategorii)

| Grupa | Kategoria (`slug`) | Rekordy | `complete` | `partial` / `legacy` | Główne źródło w `vendor/pob2` |
|---|---|---:|---:|---:|---|
| Umiejętności | `active_skill_gem` | `412` | `125` | `287` | `src/Data/Gems.lua` + `src/Data/Skills/act_*.lua`, `other.lua` |
| Umiejętności | `support_gem` | `657` | `313` | `344` | `src/Data/Gems.lua` + `src/Data/Skills/sup_*.lua` |
| Umiejętności | `spirit_gem` | `175` | `64` | `111` | `src/Data/Gems.lua` + `src/Data/Skills/*.lua` (`Persistent`/`Meta`/`Spirit`) |
| Umiejętności | `granted_skill` | `599` | `437` | `162` | `src/Data/Skills/*.lua` (skille z przedmiotów, triggerów i minionów) |
| Przedmioty | `unique_item` | `507` | `226` | `281` | `src/Data/Uniques/*.lua` + `Special/Generated.lua` (`ItemClass`) |
| Przedmioty | `base_item` | `1 869` | `1 732` | `137` | `src/Data/Bases/*.lua` |
| Przedmioty | `item_modifier` | `10 588` | `8 682` | `1 906` | `src/Data/Mod*.lua` (9 domen afiksów i modyfikatorów) |
| Przedmioty | `flask` | `19` | `19` | `0` | `src/Data/Bases/flask.lua` (`Life` / `Mana`) |
| Przedmioty | `charm` | `13` | `0` | `13` | `src/Data/Bases/flask.lua` (`Charm`) + `CharmEmpowerments.lua` |
| Przedmioty | `jewel` | `25` | `25` | `0` | `src/Data/Bases/jewel.lua` (`9` baz) + `16` progów `jewelRadii` |
| Przedmioty | `rune` | `400` | `302` | `98` | `src/Data/ModRunes.lua` (`318` Runes/SoulCores/Idols) + `Essence.lua` (`82`) |
| Przedmioty | `anointment` | `26` | `26` | `0` | `src/Data/LiquidEmotions.lua` |
| Drzewko `1_0` | `character_class` | `10` | `10` | `0` | `src/TreeData/1_0/tree.json` |
| Drzewko `1_0` | `ascendancy` | `27` | `27` | `0` | `src/TreeData/1_0/tree.json` |
| Drzewko `1_0` | `keystone` | `41` | `24` | `17` | `src/TreeData/1_0/tree.json` (`38`) + `Modules/Data.lua` (`3` poza drzewkiem) |
| Drzewko `1_0` | `notable` | `1 326` | `925` | `401` | `src/TreeData/1_0/tree.json` (`1 066` głównych + `260` Ascendancy) |
| Drzewko `1_0` | `passive_node` | `3 645` | `3 362` | `283` | `src/TreeData/1_0/tree.json` (małe pasywki, `66` gniazd klejnotów, starty) |
| Mechaniki | `damage_type` | `5` | `5` | `0` | `src/Data/Global.lua` |
| Mechaniki | `ailment` | `9` | `9` | `0` | `src/Modules/Data.lua` + `src/Data/Misc.lua` |
| Mechaniki | `charge` | `7` | `7` | `0` | `src/Data/Misc.lua` + `src/Modules/ConfigOptions.lua` |
| Mechaniki | `buff` | `36` | `24` | `12` | `src/Modules/ConfigOptions.lua` (`24`) + `Data/Pantheons.lua` (`12` legacy) |
| Mechaniki | `debuff` | `105` | `105` | `0` | `src/Modules/Data.lua#cursePriority` + `Modules/ConfigOptions.lua` |
| Mechaniki | `condition` | `424` | `424` | `0` | `src/Modules/ConfigOptions.lua` |
| Mechaniki | `trigger` | `5` | `2` | `3` | `src/Modules/CalcTriggers.lua` + `src/Data/Global.lua` |
| Mechaniki | `attribute_requirement` | `4` | `4` | `0` | `src/Modules/Data.lua` (`Strength`, `Dexterity`, `Intelligence`, `Level`) |
| Mechaniki | `resource_cost_type` | `20` | `20` | `0` | `src/Data/Costs.lua` (`19`) + `Spirit` |
| Przeciwnicy | `enemy_modifier` | `135` | `103` | `32` | `ConfigOptions.lua`, `Data/ModMap.lua`, `Bosses.lua`/`BossSkills.lua` (`32` legacy) |
| Jednostki | `minion` | `641` | `641` | `0` | `src/Data/Minions.lua` (`32`) + `src/Data/Spectres.lua` (`609`) |
| Silnik PoB2 | `stat_mapping` | `1 050` | `1 015` | `35` | `src/Data/SkillStatMap.lua` |
| **SUMA** | **`29` kategorii** | **`22 780`** | **`18 658`** | **`4 122`** | **`120` plików źródłowych** |

---

## 3. Dokładne liczby relacji strukturalnych (`116 837` krawędzi)

| Relacja (`relation_type`) | `direct` | `inferred` | Razem | Rola w przyszłym grafie wiedzy (`E05`) |
|---|---:|---:|---:|---|
| `has_tag` | `49 626` | `1 305` | `50 931` | Dopasowywanie tagów umiejętności, typów broni i grup modyfikatorów |
| `affects_stat` | `20 616` | `506` | `21 122` | Wyszukiwanie wszystkich unikatów, run, afiksów i skilli skalujących daną statystykę PoB2 |
| `passive_connected_to` | `11 402` | `0` | `11 402` | Algorytmy najkrótszych ścieżek na drzewku `1_0` i walidacja spójności alokacji |
| `requires_attribute` | `6 636` | `0` | `6 636` | Pre-filtr wymagań `Str`/`Dex`/`Int`/`Level` w Pythonie przed wywołaniem LuaJIT |
| `grants_stat` | `6 373` | `177` | `6 550` | Wyszukiwanie węzłów drzewka, Keystones, Notables i buffów dających poszukiwany efekt |
| `has_modifier` | `4 481` | `0` | `4 481` | Powiązanie unikatów i esencji z konkretnymi liniami i identyfikatorami afiksów |
| `grants_skill` | `3 619` | `0` | `3 619` | Wykrywanie darmowych skilli nadawanych przez berła (`Sceptres`), unikaty i supporty |
| `activates_on_condition` | `3 199` | `345` | `3 544` | Identyfikacja warunków utrzymania efektu (`LowLife`, `Stationary`, `Recently`, Charm triggers) |
| `anointed_with` | `2 613` | `0` | `2 613` | Dobór najlepszego namaszczenia amuletu (*Distilled Emotions*) bez wydawania punktów drzewka |
| `restricts_mechanic` | `1 752` | `0` | `1 752` | Odrzucanie nielegalnych kombinacji supportów, duplikatów `gemFamily` i niezgodnych broni |
| `supports_mechanic` | `1 248` | `0` | `1 248` | Generowanie wyłącznie kompatybilnych kandydatów supportów dla dowolnego aktywnego skilla |
| `deals_damage_type` | `1 036` | `12` | `1 048` | Analiza konwersji, penetracji i dolegliwości żywiołowych/fizycznych/chaosu |
| `has_resource_cost` | `748` | `100` | `848` | Budżetowanie `Mana`, `Life`, `Rage` oraz rezerwacji `Spirit` |
| `ascendancy_has_node` | `509` | `0` | `509` | Filtrowanie węzłów dostępnych wyłącznie dla wybranej podklasy postaci |
| `uses_base_item` | `507` | `0` | `507` | `100%` pokrycia bazy każdego unikatu (`507/507`) — dziedziczenie pancerza, Spiritu i implicitów |
| `class_has_ascendancy` | `27` | `0` | `27` | Przypisanie podklas do 10 klas bazowych na drzewku `1_0` |

---

## 4. Wyniki walidacji i testów automatycznych

1. **Pełny zestaw regresyjny `.\.venv\Scripts\python.exe -m unittest -v`:**
   - **`Ran 30 tests in 170.196s — OK`** (kod wyjścia `0`):
     - `3` testy kolejki `E00` (`test_main.py`)
     - `8` testów mostka `E01` (`tests/test_e01_pob2.py`)
     - `4` testy optymalizatora supportów `E02` (`tests/test_e02_support_opt.py`)
     - `5` testów silnika nocnego `E03` (`tests/test_e03_night_runner.py`)
     - `8` nowych testów bazy wiedzy `E04A` (`tests/test_e04a_knowledge.py`: migracje i strażnik sum kontrolnych, pełne odtworzenie bazy od zera i walidator 8/8, idempotentny re-import z zerową liczbą zmian, detekcja `added`/`modified`/`removed` w `entity_history`, odporność na uszkodzony rekord i wznawianie `--resume-snapshot`, wyszukiwarka FTS5 i relacje `direct`/`inferred`, wszystkie 8 komend CLI w trybie tekstowym i `--json`, oraz endpointy HTTP panelu z nieblokującym importem w tle)
     - `2` testy regresyjne panelu `E08` (`tests/test_panel.py`)
2. **Walidator `.\.venv\Scripts\python.exe -m exilemind knowledge validate`:**
   - `overall_status = "ok"`, **`8 / 8` kontroli zaliczonych** (`schema_migrations`, `sqlite_integrity_and_foreign_keys`, `no_duplicates_and_fts_parity`, `all_categories_populated`, `source_data_parity`, `relations_integrity`, `missing_and_partial_data_tracking`, `search_performance_and_recall`).
3. **Składnia JavaScript panelu (`node --check exilemind/panel.js`):**
   - Kod wyjścia `0` (zgodność z restrykcyjnym nagłówkiem `Content-Security-Policy: default-src 'self'`).

---

## 5. Brakujące kategorie wiedzy i ograniczenia aktualnych danych (`PoB2 v0.27.0`)

1. **Brak dokładnego numeru patcha klienta PoE2 w PoB2:** PoB2 eksponuje jedynie `liveTargetVersion = "0_1"` oraz wersję drzewka `1_0`.
2. **Duplikaty kluczy w surowym `src/Data/Gems.lua`:** plik zawiera `1 248` bloków tekstowych, lecz `2` identyfikatory (`SkillGemElementalPenetrationSupport`, `SkillGemSkeletalSniper`) występują wielokrotnie, przez co w pamięci Lua (`data.gems`) aktywne są `1 244` unikatowe klucze gemów.
3. **Puste placeholdery w `vendor/pob2` (`11` plików):** brak unikatów w kategoriach `axe`, `claw`, `coin`, `fishing`, `flail`, `incursionlimb`, `soulcore`, `tincture`, `traptool`, `Special/race` oraz pusty `ModIncursionLimb.lua`.
4. **Częściowe wsparcie nowych mechanik PoE2 przez `ModParser` i `SkillStatMap`:** `4 122` encji (m.in. `281/507` unikatów, `344/657` supportów, `701/5009` węzłów drzewka) zawiera linie modyfikatorów lub statystyki nie w pełni odwzorowane w silniku obliczeniowym PoB2 `v0.27.0`. Baza oznacza je uczciwie jako `partial` / `unparsed_in_pob2`, co pozwala ostrzec użytkownika zamiast ufać zaniżonemu lub zawyżonemu wynikowi DPS/EHP.
5. **Spuścizna PoE1 w plikach bossów i panteonu:** `Data/Bosses.lua`, `Data/BossSkills.lua` i `Data/Pantheons.lua` w `v0.27.0` zawierają jeszcze dane z PoE1 (`Shaper`, `Sirus`, `Maven`), oznaczone statusem `legacy_carryover`.
6. **Brak danych rynkowych, wag losowania afiksów i tabel dropu:** PoB2 nie zawiera cen rynkowych, prawdziwych wag losowania modyfikatorów (jedynie flagi `0/1`) ani źródeł wypadania przedmiotów w grze.

---

## 6. Rekomendacje dotyczące Etapu `E04B`

1. **Importer statycznych danych `RePoE-PoE2` (MIT, offline JSON snapshot):** wzbogacenie tabeli `item_modifier` o rzeczywiste liczbowe wagi losowania afiksów (`spawn_weights`) do oceny trudności i kosztu wytworzenia przedmiotów rzadkich (*Rare items*).
2. **Lokalny importer migawek cenowych CSV/JSON (`local/prices/`):** powiązanie unikatów, run, Soul Cores i Distilled Emotions ze znacznikiem ligi, daty i waluty (`Divine` / `Exalted`), umożliwiające twardą weryfikację budżetu z `config/profile.json` zgodnie z `docs/RESEARCH_PROTOCOL.md` pkt 5.
3. **Lokalny katalog profili Pinnacle Bossów PoE2:** zdefiniowanie weryfikowalnych profili obrażeń i penetracji dla rzeczywistych bossów PoE2 (*Arbiter of Ash*, *Xesht*, *Olroth*, *Zarokh*) niezależnie od zaszłości PoE1 w `Data/Bosses.lua`.

---

## 7. Wykorzystanie bazy `knowledge.sqlite3` do analizy rzeczywistej postaci gracza

Zgromadzone w `E04A` dane umożliwiają natychmiastową budowę lokalnego modułu **Build Diagnostic & Experiment Planner** bez udziału AI:

1. **Detekcja „ślepych plam” PoB2 na postaci gracza:** natychmiastowe sprawdzenie zaimportowanego XML postaci pod kątem gemów, supportów, unikatów i węzłów drzewka mających w `knowledge.sqlite3` status `partial` lub `unparsed_in_pob2` — ostrzeżenie gracza, które elementy jego buildu nie są liczone przez PoB2.
2. **Audyt wąskich gardeł i błędów konstrukcyjnych postaci:**
   - wykrycie niewykorzystanego budżetu `Spirit` lub konfliktu rezerwacji między `Weapon Set 1` i `Weapon Set 2` (dzięki znajomości `base_spirit` na berłach i `spirit_reservation_lvl1` w kategorii `spirit_gem`),
   - wykrycie brakujących lub źle dobranych Charmów (`charm`) względem luk w odpornościach i podatności na `Freeze` / `Stun` / `Bleed`,
   - wykrycie pustych lub suboptymalnych gniazd `Rune` / `Soul Core` (`rune`) oraz braku namaszczenia amuletu (`anointment` + `960` receptur `anointed_with`).
3. **Inteligentne zawężanie przestrzeni eksperymentów dla `NightRunner` (`100×` mniejsza przestrzeń przeszukiwań):**
   - zamiast testować w ciemno setki niekompatybilnych gemów lub odległych węzłów, planer jednym zapytaniem SQL po `supports_mechanic`, `restricts_mechanic` i `requires_attribute` wybiera wyłącznie legalne supporty spełniające atrybuty postaci,
   - po krawędziach `passive_connected_to` oraz `grants_stat` znajduje najbliższe niealokowane węzły `notable` i `keystone` (w promieniu `1–4` punktów drzewka lub poprzez najlepsze namaszczenie amuletu) skalujące dokładnie te statystyki (`affects_stat`), których używa główny skill postaci, i przekazuje je do weryfikacji pomiarowej `baza / A / B / A+B` w silniku PoB2.
