# Pokrycie Bazy Wiedzy PoE 2 / PoB2 (`docs/KNOWLEDGE_COVERAGE.md`)

> **Zastrzeżenie metodologiczne:** Poniższe liczby odzwierciedlają zweryfikowane pokrycie lokalnego, przypiętego repozytorium `vendor/pob2` (`PathOfBuilding-PoE2 v0.27.0`, commit `fe64d19f40608af7595d4a737441c7651aa33e2f`, drzewko `1_0`, `liveTargetVersion = "0_1"`). **Nie oznaczają one pełnego pokrycia wszystkich mechanik serwera gry Path of Exile 2.** Wszędzie tam, gdzie parser PoB2 nie obsługuje jeszcze danej statystyki lub plik w upstreamie jest pustym placeholderem albo pozostałością z PoE1, baza oznacza to jawnie w polu `completeness_status`.

---

## 1. Zestawienie ilościowe `local/knowledge.sqlite3`

- **Aktywne encje ogółem:** **`22 780`** w **`29 / 29`** zdefiniowanych kategoriach
  - Pełne wsparcie w silniku PoB2 (`completeness_status = 'complete'`): **`18 658`** (`81.91%`)
  - Częściowe wsparcie, nieparsowane linie lub wpisy legacy (`partial` / `unparsed_in_pob2` / `legacy_carryover`): **`4 122`** (`18.09%`)
- **Zarejestrowane pliki źródłowe (`knowledge_sources`):** **`120`** plików z sumami SHA-256 (`106` wypełnionych modułów PoB2, `11` pustych placeholderów `return {}`, `3` pliki ze spuścizną PoE1)
- **Relacje strukturalne (`entity_relations`):** **`116 837`** krawędzi
  - Relacje bezpośrednio potwierdzone strukturą danych (`origin_kind = 'direct'`, `confidence = 1.0`): **`114 392`** (`97.91%`)
  - Relacje wywnioskowane regułowo z flag/opisów (`origin_kind = 'inferred'`, `confidence = 0.75–0.90`): **`2 445`** (`2.09%`)

---

## 2. Pokrycie według kategorii (`29` kategorii)

| Kategoria (`category`) | Opis | Liczba rekordów | `complete` w PoB2 | `partial` / `unparsed` / `legacy` | Uwagi o kompletności danych w `PoB2 v0.27.0` |
|---|---|---:|---:|---:|---|
| `active_skill_gem` | Aktywne gemy umiejętności | `412` | `125` | `287` | Wszystkie aktywne gemy z `Data/Gems.lua`; status `partial` oznacza co najmniej 1 statystykę opisu gemu niemającą wpisu w `SkillStatMap.lua` (np. efekty wizualne, celowanie lub nowe interakcje PoE2). |
| `support_gem` | Gemy wsparcia (Standard + Lineage) | `657` | `313` | `344` | Pełne wyrażenia `requireSkillTypes` / `excludeSkillTypes` / `gemFamily`; `344` supporty posiadają co najmniej 1 nieobsługiwaną w kalkulatorze PoB2 statystykę (np. `Arcane Surge`). |
| `spirit_gem` | Gemy Spiritu (Persistent / Meta / Herald / Aura) | `175` | `64` | `111` | Buff-gemy, Heraldy, Aury i Meta-gemy rezerwujące `Spirit` (`412 + 657 + 175 = 1 244` unikatowe klucze `data.gems`). Częstotliwość wyzwalania Meta-gemów nie jest symulowana czasowo przez PoB2. |
| `granted_skill` | Umiejętności nadawane i wewnętrzne | `599` | `437` | `162` | Pozostałe definicje `data.skills` (`412 + 657 + 175 + 599 = 1 843` wszystkie wpisy `data.skills`): skille z berła/unikatów (`Grants Skill`), wyzwalane efekty supportów i ataki minionów. |
| `unique_item` | Przedmioty unikatowe | `507` | `226` | `281` | Wszystkie `507` unikatów ma w 100% rozwiązany `base_item` (`507/507`); `281` unikatów zawiera co najmniej jedną linię warunkową lub specjalną z niepustym polem `extra` w `ModParser`. `10` plików klas unikatów w PoB2 (`axe`, `claw`, `flail`, `traptool`, `soulcore` itd.) jest jeszcze pustych. |
| `base_item` | Przedmioty bazowe ekwipunku | `1 869` | `1 732` | `137` | Bronie, pancerze, tarcze, kołczany, focusy, berła (`spirit`), biżuteria; `137` baz ma implicity nieparsowane bezpośrednio przez `ModParser` (np. niestandardowe teksty). |
| `flask` | Flaszki (Life / Mana) | `19` | `19` | `0` | Pełny zestaw `9` Life Flasks i `10` Mana Flasks PoE2 (`Data/Bases/flask.lua`). |
| `charm` | Charmy reakcyjne PoE2 | `13` | `0` | `13` | Wszystkie `13` baz Charmów wraz z bonusami Wildwood Empowerment; oznaczone `partial`, ponieważ ich implicit `Used when you become Frozen/Shocked/...` jest warunkiem wyzwalania nieparsowanym jako stały modyfikator statystyczny. |
| `jewel` | Klejnoty i progi promieni | `25` | `25` | `0` | `9` baz klejnotów (`Ruby`, `Emerald`, `Sapphire`, `Diamond`, `Time-Lost` oraz `Timeless`) + `16` progów promienia `jewelRadii` (`Small`..`Very Large`, `Variable`, `Increased`). |
| `rune` | Runy, Soul Cores, Idole i Esencje | `400` | `302` | `98` | `318` obiektów gniazdowych z `Data/ModRunes.lua` (`Rune`, `SoulCore`, `Idol`, `AbyssalEye`, `CongealedMist`) + `82` esencje z `Data/Essence.lua`. |
| `anointment` | Namaszczenia (Distilled Emotions) | `26` | `26` | `0` | Wszystkie `26` emocji z `Data/LiquidEmotions.lua` powiązane z `960` węzłami Notable posiadającymi recepturę `recipe`. |
| `item_modifier` | Modyfikatory i afiksy przedmiotów | `10 588` | `8 682` | `1 906` | Afiksy `Item` (`2 672`), `Exclusive` (`6 428`), `Desecrated` (`443`), `Jewel` (`398`), `Prospero's Coin` (`323`), `Corruption` (`127`), `Flask` (`78`), `Bloodmarked` (`68`), `Charm` (`51`). |
| `character_class` | Klasy postaci | `10` | `10` | `0` | `Warrior`, `Sorceress`, `Witch`, `Ranger`, `Huntress`, `Mercenary`, `Monk`, `Druid`, `Duelist`, `Shadow` z bazowymi atrybutami `Str`/`Dex`/`Int`. |
| `ascendancy` | Podklasy (Ascendancies) | `27` | `27` | `0` | Wszystkie `27` podklas zdefiniowanych w `TreeData/1_0/tree.json` i powiązanych z `509` węzłami Ascendancy. |
| `keystone` | Węzły kluczowe (Keystones) | `41` | `24` | `17` | `38` węzłów Keystone na drzewku `1_0` + `3` dodatkowe wpisy z `Modules/Data.lua#keystones` spoza drzewka głównego (`non_tree_keystone`). |
| `notable` | Węzły znaczące (Notables) | `1 326` | `925` | `401` | `1 066` Notables drzewka głównego (w tym `960` z recepturą namaszczenia) + `260` Notables podklas Ascendancy. |
| `passive_node` | Pozostałe węzły drzewka pasywnego | `3 645` | `3 362` | `283` | `3 330` małych pasywek, `223` małe pasywki Ascendancy, `66` gniazd klejnotów i `26` węzłów startowych Ascendancy (`38 + 1 326 + 3 645 = 5 009` wszystkich funkcjonalnych węzłów `tree.json`; pominięto `434` dekoracyjne grafiki `isOnlyImage`). |
| `damage_type` | Typy obrażeń | `5` | `5` | `0` | `Physical`, `Fire`, `Cold`, `Lightning`, `Chaos`. |
| `ailment` | Statusy i dolegliwości (Ailments) | `9` | `9` | `0` | `Bleed`, `Poison`, `Ignite`, `Chill`, `Freeze`, `Shock`, `Electrocute`, `HeavyStun`, `Pin` z czasami bazowymi i typami obrażeń skalujących. |
| `charge` | Ładunki i zasoby kumulowane | `7` | `7` | `0` | `Power`, `Frenzy`, `Endurance Charge`, `Rage`, `Meta Energy`, `Elemental Infusion`, `Glory`. |
| `buff` | Wzmocnienia (Buffs) | `36` | `24` | `12` | `24` buffy bojowe z `ConfigOptions.lua` + `12` wpisów `Pantheons.lua` oznaczonych jako `legacy_carryover`. |
| `debuff` | Osłabienia, klątwy i marki | `105` | `105` | `0` | `13` klątw/marków z `cursePriority` + `92` debuffy i stany przeciwnika z `ConfigOptions.lua`. |
| `condition` | Warunki obliczeniowe i bojowe | `424` | `424` | `0` | Przełączniki `Condition:*` oraz `Multiplier:*` z `Modules/ConfigOptions.lua` ze zbadanymi modyfikatorami wyjściowymi `ModList`. |
| `trigger` | Mechaniki wyzwalania | `5` | `2` | `3` | Taksonomia wyzwalaczy PoE2 (`Meta Energy`, `Invocation`, `InbuiltTrigger`, `SupportTrigger`, `CharmTrigger`). |
| `attribute_requirement` | Atrybuty i reguły wymagań | `4` | `4` | `0` | `Strength`, `Dexterity`, `Intelligence` oraz `Character Level` wraz z bonusami bazowymi PoE2. |
| `resource_cost_type` | Typy kosztów zasobów | `20` | `20` | `0` | `19` typów z `Data/Costs.lua` + rezerwacja `Spirit`. |
| `enemy_modifier` | Modyfikatory wrogów, mapy i bossowie | `135` | `103` | `32` | `29` parametrów wroga z `ConfigOptions`, `74` afiksy map z `Data/ModMap.lua` oraz `32` presety `Bosses.lua`/`BossSkills.lua` jawnie oznaczone jako `legacy_carryover` z PoE1. |
| `minion` | Miniony i widma (Spectres) | `641` | `641` | `0` | `32` miniony gracza (`Data/Minions.lua`) + `609` widm (`Data/Spectres.lua`). |
| `stat_mapping` | Mapowania statystyk silnika PoB2 | `1 050` | `1 015` | `35` | Wszystkie wpisy `Data/SkillStatMap.lua` (`35` wpisów to puste mapowania `display-only`). |

---

## 3. Pokrycie relacji grafu wiedzy (`16` typów relacji)

| Typ relacji (`relation_type`) | Znaczenie | `direct` (`conf=1.0`) | `inferred` (`conf<1.0`) | Łącznie |
|---|---|---:|---:|---:|
| `has_tag` | `Skill / Item / Modifier → tag / SkillType` | `49 626` | `1 305` | `50 931` |
| `affects_stat` | `Modifier / Unique / Skill / Rune → statystyka PoB2` | `20 616` | `506` | `21 122` |
| `passive_connected_to` | `Passive → sąsiedni węzeł drzewka 1_0` | `11 402` | `0` | `11 402` |
| `requires_attribute` | `Skill / Item / Rune → wymagany atrybut / poziom` | `6 636` | `0` | `6 636` |
| `grants_stat` | `Passive / Keystone / Notable / Buff → nadawana statystyka` | `6 373` | `177` | `6 550` |
| `has_modifier` | `Unique / Essence → linia modyfikatora / afiks` | `4 481` | `0` | `4 481` |
| `grants_skill` | `Gem / Unique / Base / Minion → nadawana umiejętność` | `3 619` | `0` | `3 619` |
| `activates_on_condition` | `Efekt / Modyfikator / Pasywka / Charm → warunek aktywacji` | `3 199` | `345` | `3 544` |
| `anointed_with` | `Notable → Distilled Emotion (receptura 3 emocji)` | `2 613` | `0` | `2 613` |
| `restricts_mechanic` | `Support / Skill → wykluczony SkillType / broń / gemFamily` | `1 752` | `0` | `1 752` |
| `supports_mechanic` | `Support → wspierany lub dodawany SkillType` | `1 248` | `0` | `1 248` |
| `deals_damage_type` | `Skill / Ailment → typ obrażeń (Physical/Fire/Cold/Lightning/Chaos)` | `1 036` | `12` | `1 048` |
| `has_resource_cost` | `Skill / Spirit Gem / Support → koszt zasobu lub mnożnik` | `748` | `100` | `848` |
| `ascendancy_has_node` | `Ascendancy → węzły podklasy` | `509` | `0` | `509` |
| `uses_base_item` | `Unique Item → przedmiot bazowy (Base / Flask / Charm / Jewel)` | `507` | `0` | `507` |
| `class_has_ascendancy` | `Character Class → Ascendancy` | `27` | `0` | `27` |
| **RAZEM** | | **`114 392`** | **`2 445`** | **`116 837`** |

---

## 4. Zidentyfikowane braki danych poza zakresem `vendor/pob2` (do rozważenia w `E04B`)

1. **Ekonomia i ceny rynkowe:** brak cen unikatów, walut, run, Soul Cores i szablonów rzadkich przedmiotów (niezbędne do weryfikacji budżetu `3 Divine` z `config/profile.json`).
2. **Prawdziwe wagi losowania afiksów (`Spawn Weights`) i szanse craftingu:** w `Data/ModItem.lua` tablica `weightVal` przechowuje wartości binarne `1` lub `0` (czy afiks może pojawić się na danym tagu przedmiotu), bez liczbowych wag prawdopodobieństwa z plików `.datc64` gry (dostępnych np. w projekcie `repoe-fork/repoe` dla PoE2).
3. **Źródła pozyskania (*Drop Tables / Boss Drops / Uncut Gem Tiers*):** brak informacji, z którego bossa endgamowego wypada dany unikat lub Lineage Support.
4. **Natywne profile pinnacle bossów PoE2:** `Data/Bosses.lua` i `Data/BossSkills.lua` w `PoB2 v0.27.0` zawierają jeszcze presety bossów z PoE1 (`Shaper`, `Sirus`, `Maven`), zamiast dedykowanych bossów PoE2 (*Arbiter of Ash*, *Xesht*, *Olroth*, *King in the Mists*, *Zarokh*).
5. **Dane przestrzenne i klatki animacji:** brak czasów animacji ruchu, geometrii trafień wielokrotnych (*shotgunning*) oraz rzeczywistej częstotliwości generowania ładunków/energii w walce na mapach.
