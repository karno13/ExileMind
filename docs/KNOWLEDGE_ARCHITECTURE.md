# Architektura Bazy Wiedzy ExileMind (`E04A`)

## 1. Cel i granice architektoniczne

Warstwa wiedzy (`exilemind/knowledge/`) tworzy lokalną, deterministyczną bazę strukturalną Path of Exile 2 opartą na przypiętym repozytorium `vendor/pob2` (`PathOfBuilding-PoE2 v0.27.0`, commit `fe64d19f40608af7595d4a737441c7651aa33e2f`).

Kluczowe zasady:
- **Rozdział logiczny i fizyczny baz SQLite:** Baza wiedzy znajduje się w `local/knowledge.sqlite3` (tryb `WAL`), całkowicie oddzielona od produkcyjnej bazy eksperymentów `local/research.sqlite3` oraz bazy demonstracyjnej `local/demo-v1.sqlite3`.
- **100% offline i zero AI w runtime:** Podczas ekstrakcji, importu, wyszukiwania i analizy aktywny jest `OfflineNetworkGuard` (blokada gniazd sieciowych). Żadne zapytania nie korzystają z zewnętrznych API ani modeli LLM.
- **Nienaruszalność `vendor/pob2`:** Zewnętrzny ekstraktor LuaJIT znajduje się w `exilemind/lua/pob2_knowledge_dump.lua` i uruchamiany jest przez `exilemind/lua_host.py` z natywną biblioteką `vendor/pob2/runtime/lua51.dll` oraz `lua-utf8.dll`. Kopia upstream pozostaje w 100% niemodyfikowana.
- **Ekstrakcja natywna zamiast kruchych wyrażeń regularnych:** Moduły Lua (`Data/Gems.lua`, `Data/Skills/*.lua`, `Data/Bases/*.lua`, `Data/Uniques/*.lua`, `Data/Mod*.lua`, `Modules/Data.lua`, `Modules/ConfigOptions.lua`) są ewaluowane bezpośrednio przez silnik `HeadlessWrapper.lua`, `ItemClass` oraz `ModParser` (`modLib.parseMod` z `ModCache`), a drzewko `TreeData/1_0/tree.json` łączone jest z przeliczonymi współrzędnymi i sparsowanymi modyfikatorami `PassiveTreeClass`.

---

## 2. Przepływ danych (Data Pipeline)

```
vendor/pob2/src/{Data,Modules,TreeData,GameVersions.lua}
        │
        ├──► inventory.py (SHA-256 każdego pliku źródłowego, manifest_sha256,
        │                  detekcja pustych placeholderów i plików legacy PoE1)
        │
        ▼
exilemind/lua_host.py ──► exilemind/lua/pob2_knowledge_dump.lua (HeadlessWrapper + LuaJIT)
        │                  Strumieniowy zrzut JSON / JSONL (niskie zużycie RAM < 100 MB):
        │                  meta.json, skills.jsonl, gems.jsonl, bases.jsonl, uniques.jsonl,
        │                  item_mods.jsonl, runes_and_crafting.jsonl, tree_parsed.jsonl,
        │                  config_and_enemies.jsonl
        ▼
exilemind/knowledge/importers.py (KnowledgeImporter — 5 modułowych etapów transakcyjnych)
        ├── stage_1_mechanics_and_enemies
        ├── stage_2_skills_and_gems
        ├── stage_3_items_and_bases
        ├── stage_4_item_modifiers
        └── stage_5_passive_tree
        │
        ▼
local/knowledge.sqlite3 (SQLite WAL + FTS5 + entity_relations + entity_history)
        │
        ├──► CLI: `python -m exilemind knowledge {inventory,import,status,validate,search,inspect,relations,diff}`
        ├──► Panel HTTP (127.0.0.1:8765): zakładka Knowledge Base (nieblokujący import w tle)
        └──► Przyszłe etapy: E04B (zewnętrzne snapshoty offline), E05 (graf synergii), diagnostyka buildu gracza
```

---

## 3. Schemat bazy `local/knowledge.sqlite3` i migracje

Migracje zarządzane są przez tabelę `schema_migrations(version, name, checksum, applied_utc)`. Każda migracja ma weryfikowany skrót SHA-256 (`checksum`); niezgodność sumy kontrolnej przerywa uruchomienie wyjątkiem `RuntimeError`, chroniąc spójność schematu.

- **Migracja `v1` (`001_core_knowledge_tables`):**
  - `knowledge_snapshots` — rejestr przebiegów importu (`snapshot_id`, wersja i commit PoB2, `tree_version`, `game_version`, `game_version_confirmed`, `source_manifest_hash`, lista zaplanowanych i ukończonych etapów do wznawiania `resume`, czasy i podsumowanie).
  - `knowledge_sources` — rejestr plików źródłowych (`source_id`, `source_kind` z otwartą przestrzenią na przyszłe `external_*` w E04B, `relative_path`, `sha256`, `byte_size`, `completeness_status`).
  - `import_stage_runs` — punkt kontrolny każdego z 5 etapów importu (`status`, liczba encji/relacji, błędy, czas).
  - `entities` — aktualny stan encji wiedzy ze stabilnym kluczem `entity_id` (np. `gem:Metadata/Items/Gems/SkillGemFireball`, `unique:amulet:astramentis_stellar_amulet`, `keystone:1_0:45918`), zawierający zarówno `normalized_json` (do analiz algorytmicznych), jak i `raw_json` (surowy zapis źródłowy), `data_hash` (SHA-256), `completeness_status` (`complete`, `partial`, `unparsed_in_pob2`, `legacy_carryover`), `version_num` oraz flagę `is_active`.
  - `entity_attributes` — znormalizowana tabela `EAV` (`entity_id`, `attr_key`, `num_value`, `text_value`, `unit`) indeksowana po kluczu i wartości liczbowej do błyskawicznych zapytań zakresowych (np. `req_int <= 120`, `spirit_reservation_lvl1 <= 30`).
  - `entity_relations` — krawędzie grafu wiedzy z jawnym rozróżnieniem `origin_kind IN ('direct', 'inferred')`, wagą `confidence` (`1.0` dla relacji bezpośrednio potwierdzonych strukturą PoB2, `< 1.0` dla relacji wywnioskowanych regułowo), `evidence_source`, opcjonalnym kluczem obcym `target_entity_id` (gdy cel jest encją w tabeli `entities`) oraz symbolicznym `target_ref` (np. `stat:FireMin`, `tag:spell`).
  - `entity_history` — pełny dziennik wersjonowania (`added`, `modified` wraz z różnicą pól `before`/`after` w `diff_json`, `removed` przy dezaktywacji encji usuniętej w nowszej wersji danych).
  - `import_errors` — izolowany rejestr błędów częściowych (`warning` / `error`) ze wskazaniem etapu, źródła i klucza rekordu.
- **Migracja `v2` (`002_analytical_and_graph_indexes`):** indeksy B-drzewa po kategoriach, `LOWER(name)`, `source_key`, `completeness_status`, atrybutach liczbowych/tekstowych, wierzchołkach źródłowych i docelowych grafu relacji oraz historii migawek.
- **Migracja `v3` (`003_fts5_fulltext_index`):** tabela wirtualna `entities_fts` oparta na silniku **SQLite FTS5** (`unicode61 remove_diacritics 2`) z rankingiem `BM25` ważonym po nazwie, tagach, podsumowaniu i treści oraz automatycznym fallbackiem `LIKE`, gdyby środowisko nie posiadało rozszerzenia FTS5.

---

## 4. Gwarancje transakcyjne, idempotentność i wznawianie

1. **Idempotentność i brak duplikatów:** Każda encja ma deterministyczny `entity_id` oraz kanoniczny `data_hash`. Ponowny import tych samych danych nie tworzy nowych wierszy w `entities`, nie dopisuje fałszywych zmian do `entity_history` (`added=0, modified=0, removed=0`) i pomija przepisywanie niezmienionych krawędzi w `entity_relations`.
2. **Transakcyjność etapowa (`BEGIN IMMEDIATE`):** Każdy z 5 etapów zapisuje zmiany w jednej atomowej transakcji SQLite WAL. Awaria w trakcie etapu wycofuje (`ROLLBACK`) wyłącznie bieżący etap.
3. **Odporność na błędy częściowe:** Błąd pojedynczego rekordu wewnątrz importera jest przechwytywany, rejestrowany w `import_errors` i nie przerywa importu pozostałych rekordów ani kolejnych kategorii.
4. **Wznawianie (`--resume-snapshot <ID>`):** Pole `import_stage_runs` pamięta ukończone etapy danej migawki; wznowienie pomija etapy ze statusem `done` i wykonuje wyłącznie brakujące etapy, po czym domyka wiązanie relacji międzyetapowych (`resolve_cross_stage_relation_targets`) i spójność indeksu FTS5.

---

## 5. Rozszerzalność pod zewnętrzne źródła wiedzy (`E04B`)

Schemat został przygotowany pod przyszłe dołączenie zewnętrznych źródeł offline (np. `repoe-fork/repoe` PoE2 JSON, oficjalny `poe2-skilltree-export`, lokalne migawki cen CSV/JSON):
- `knowledge_sources.source_kind` pozwala rejestrować nowe przestrzenie nazw (`repoe_json`, `trade_csv_snapshot`) obok `pob2_lua` i `pob2_json`.
- `entity_relations` przechowuje `evidence_source`, `origin_kind` i `confidence`, umożliwiając współistnienie faktów z różnych źródeł bez nadpisywania danych bazowych PoB2.
