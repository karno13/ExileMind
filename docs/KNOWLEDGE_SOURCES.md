# Źródła Danych Bazy Wiedzy (`docs/KNOWLEDGE_SOURCES.md`)

## 1. Podstawowe źródło w Etapie E04A

- **Repozytorium upstream:** `PathOfBuildingCommunity/PathOfBuilding-PoE2` (licencja **MIT**, dane gry `(c) Grinding Gear Games`).
- **Lokalizacja:** `vendor/pob2/` (wykluczone z Git w `.gitignore`, stan `git status --porcelain` czysty — zero modyfikacji).
- **Przypięta wersja PoB2:** tag `v0.27.0`, commit `fe64d19f40608af7595d4a737441c7651aa33e2f`.
- **Wersja drzewka i celu gry w PoB2 (`src/GameVersions.lua`):**
  - `liveTargetVersion = "0_1"`
  - `treeVersionList = { "0_1", "0_2", "0_3", "0_4", "0_5", "1_0" }` (`latestTreeVersion = "1_0"`)
  - **Uwaga o wersji klienta PoE2:** PoB2 `v0.27.0` nie przechowuje oficjalnego numeru buildu klienta GGG (np. `0.2.0f` / `0.4.0`), operując wersją drzewka `1_0` oraz etykietami wariantów unikatów (`Variant: Pre 0.2.0`, `Variant: Pre 0.4.0`, `Variant: Current`). W bazie wiedzy wersja gry oznaczana jest uczciwie jako `poe2_pob_target_0_1_tree_1_0` z flagą `game_version_confirmed = 0`.

---

## 2. Katalog przeskanowanych źródeł w `vendor/pob2/src/`

### 2.1. Gemy, umiejętności i mapowania statystyk
| Plik w `vendor/pob2/` | Format | Rola i zawartość | Identyfikatory źródłowe |
|---|---|---|---|
| `src/Data/Gems.lua` | Tabela Lua | Słownik wszystkich gemów graczy (aktywne, Spirit/Persistent/Meta, Support oraz Lineage Support): tagi, wymagania `reqStr`/`reqDex`/`reqInt`, `gemType`, `gemFamily`, `weaponRequirements`, `Tier`, `naturalMaxLevel`. Uwaga audytowa: surowy plik zawiera `1 248` bloków tekstowych, ale `2` klucze (`SkillGemElementalPenetrationSupport`, `SkillGemSkeletalSniper`) są powtórzone w pliku upstream, dając **`1 244` unikatowe klucze Lua** w `data.gems`. | `Metadata/Items/Gems/...` (`gameId` + `variantId` + `grantedEffectId`) |
| `src/Data/Skills/act_str.lua`, `act_dex.lua`, `act_int.lua`, `other.lua` | Funkcje ładujące Lua | Definicje `grantedEffect` aktywnych umiejętności, buffów Spiritu, umiejętności z przedmiotów i wyzwalanych efektów (`1 843` wpisów łącznie z supportami i minionami): `skillTypes`, `castTime`, tabela `levels` (`critChance`, `levelRequirement`, `cost`, `spiritReservationFlat`), `qualityStats`, `statSets`. | `grantedEffectId` (np. `FireballPlayer`, `ArcPlayer`) |
| `src/Data/Skills/sup_str.lua`, `sup_dex.lua`, `sup_int.lua` | Funkcje ładujące Lua | Definicje efektów gemów wsparcia: wyrażenia RPN w `requireSkillTypes`, `excludeSkillTypes`, `addSkillTypes`, `gemFamily`, mnożniki kosztu `manaMultiplier` i stałe statystyki. | `Support...Player` |
| `src/Data/Skills/minion.lua`, `spectre.lua` | Funkcje ładujące Lua | Umiejętności wykonywane przez przywołane miniony i widma. | `skillId` |
| `src/Data/SkillStatMap.lua` | Funkcja mapująca Lua | `1 050` reguł tłumaczących wewnętrzne statystyki gry GGG na modyfikatory silnika obliczeniowego PoB2 (`makeSkillMod`, `makeFlagMod`, `makeSkillDataMod`). Kluczowe źródło do wykrywania efektów nieobsługiwanych jeszcze w PoB2. | Nazwa statystyki GGG (np. `spell_minimum_base_fire_damage`) |
| `src/Data/Costs.lua` | Tabela Lua | `19` definicji typów kosztów zasobów (`Mana`, `Life`, `ES`, `Rage`, `Ward`, warianty procentowe i na minutę, `Soul`). | `Resource` (`1..19`) |

### 2.2. Przedmioty bazowe, flaszki, charmy, klejnoty, unikaty i rzemiosło
| Plik w `vendor/pob2/` | Format | Rola i zawartość | Status w `v0.27.0` |
|---|---|---|---|
| `src/Data/Bases/*.lua` (29 plików) | Funkcje ładujące Lua | `1 910` baz przedmiotów: bronie (w tym PoE2 `crossbow`, `spear`, `flail`, `talisman`, `sceptre` ze `spirit`, `focus`, `traptool`), pancerze, biżuteria, `19` flaszek (`Life`/`Mana`), `13` charmów (`Charm` z warunkiem automatycznego użycia) i `9` baz klejnotów (`Ruby`/`Emerald`/`Sapphire`/`Diamond`, `Time-Lost` oraz `Timeless`). | Kompletne w PoB2 |
| `src/Data/Uniques/*.lua` + `Special/*.lua` (32 pliki) | Szablony tekstowe PoB | `507` unikatów parsowanych natywnie przez `ItemClass` (`new("Item"):Item(raw, "UNIQUE", true)`), z pełnym rozwiązaniem bazy (`base.id`), wariantów patchowych, wymagań oraz modyfikatorów `ModParser`. | Częściowe (`10` plików to puste placeholdery `return {}`: `axe`, `claw`, `coin`, `fishing`, `flail`, `incursionlimb`, `soulcore`, `tincture`, `traptool`, `Special/race`, a `Special/New` zawiera jedynie komentarz) |
| `src/Data/ModItem.lua`, `ModFlask.lua`, `ModCharm.lua`, `ModJewel.lua`, `ModCorrupted.lua`, `ModVeiled.lua` (Desecrated), `ModBloodmarked.lua`, `ModAssassinCoin.lua`, `ModItemExclusive.lua` | Tabele Lua | `10 588` definicji afiksów i modyfikatorów przedmiotów (`Prefix`, `Suffix`, `Corrupted`, `Desecrated` itd.) z grupą `group`, poziomem `level`, tagami `modTags`, flagami pojawiania `weightKey`/`weightVal` i skrótami `tradeHashes`. `ModIncursionLimb.lua` jest pustym placeholderem. | Kompletne w zakresie tekstu i parsera; `weightVal` przechowuje wyłącznie wartości logiczne `1`/`0`, a nie wagi losowania GGG |
| `src/Data/ModRunes.lua` | Tabela Lua | `318` obiektów osadzalnych w gniazdach (`Rune`, `SoulCore`, `Idol`, `AbyssalEye`, `CongealedMist`) z rozbiciem efektów na typ gniazda (`weapon`, `helmet`, `body armour`, `boots`, `gloves`, `focus` itd.), limitem i `levelReq`. | Kompletne w PoB2 |
| `src/Data/Essence.lua` | Tabela Lua | `82` esencje rzemieślnicze (Lesser, Standard, Greater, Perfect, Corrupted) z mapowaniem gwarantowanego modyfikatora na klasę przedmiotu. | Kompletne w PoB2 |
| `src/Data/LiquidEmotions.lua` | Tabela Lua | `26` emocji Delirium (*Distilled / Liquid Emotions*, standardowe oraz *Ancient* dla Time-Lost Jewels) używanych do namaszczania (*Anointments*) węzłów Notable i modyfikacji klejnotów. | Kompletne w PoB2 |
| `src/Data/CharmEmpowerments.lua` | Tabela Lua | `25` bonusów Wildwood Empowerment przypisanych do bazowych i unikatowych Charmów. | Kompletne w PoB2 |
| `src/Data/VerisiumCrafts.lua` | Tabela Lua | Reguły transformacji baz w systemie Runeforging / Runemastering. | Pomocnicze w PoB2 |

### 2.3. Drzewko pasywne, klasy i podklasy (Ascendancies)
| Plik w `vendor/pob2/` | Format | Rola i zawartość | Status w `v0.27.0` |
|---|---|---|---|
| `src/TreeData/1_0/tree.json` (oraz `0_1`..`0_5`) | JSON + preprocessing `PassiveTree.lua` | `5 443` rekordy węzłów w `1_0` (`5 009` węzłów funkcjonalnych po odjęciu `434` dekoracyjnych grafik `isOnlyImage`): `38` Keystones na drzewku (+ `5` dodatkowych na liście `data.keystones` spoza drzewka `1_0`), `1 326` Notables (`1 066` głównych + `260` Ascendancy, w tym `960` z recepturą `recipe` namaszczenia), `3 645` małych pasywek/gniazd klejnotów/punktów startowych, `10` klas postaci, `27` podklas Ascendancy oraz krawędzie sąsiedztwa `connections`. | Częściowe wsparcie parsera: `353` węzły mają `unknown=true`, a `382` węzły `extra=true` w `ModParser.lua` |
| `src/Data/ClusterJewels.lua`, `src/Data/TimelessJewelData/*` | Tabele Lua | Dane pomocnicze dla klejnotów klastrowych i Timeless. | Obecne w upstream |

### 2.4. Mechaniki walki, warunki, miniony i modyfikatory wrogów
| Plik w `vendor/pob2/` | Format | Rola i zawartość | Status w `v0.27.0` |
|---|---|---|---|
| `src/Data/Global.lua` | Stałe Lua | Flagi bitowe `ModFlag`, `KeywordFlag` oraz pełna enumeracja `333` typów `SkillType` (w tym nowe mechaniki PoE2: `Meta`, `Invocation`, `Persistent`, `CrossbowAmmoSkill`, `Shapeshift`, `Bear`, `Wolf`, `Wyvern`, `ConsumesInfusion`, `Parried`, `Glory`). | Kompletne w PoB2 |
| `src/Data/Misc.lua` + `src/Modules/Data.lua` | Tabele Lua | `gameConstants` (progi Stun/Freeze/Electrocute/Pin, bazowe czasy trwania i mnożniki Ailmentów, limity Evasion/Deflect/Block/Resist), `characterConstants`, `monsterConstants`, tabele skalowania życia/obrażeń/pancerza potworów wg poziomu `1..100`, priorytety klątw `cursePriority` i promienie klejnotów `jewelRadii`. | Kompletne w PoB2 |
| `src/Modules/ConfigOptions.lua` | Tabela opcji + funkcje `apply` | Ponad `420` ustrukturyzowanych przełączników symulacji w sekcjach `General`, `Skill Options`, `When In Combat`, `For Effective DPS`, `Enemy Stats` — źródło warunków `Condition:*`, mnożników `Multiplier:*`, buffów bojowych, debuffów i parametrów przeciwnika. | Kompletne w PoB2 |
| `src/Modules/CalcTriggers.lua` | Moduł obliczeniowy Lua | Zasady wyliczania kosztu i gromadzenia `Energy` dla Meta-gemów PoE2 (`calcSocketedSkillEnergy`, `calcMaxEnergy`) oraz Invocations. | Częściowe (brak symulacji przestrzennej częstości zdarzeń w walce) |
| `src/Data/Minions.lua` + `src/Data/Spectres.lua` | Funkcje ładujące Lua | `641` definicji jednostek (`32` miniony gracza + `609` widm `Spectres`) z mnożnikami życia/obrażeń, odpornościami, kosztem `spectreReservation` / `companionReservation` i listą skilli. | Kompletne w PoB2 |
| `src/Data/ModMap.lua` | Tabela Lua | Afiksy map/waystone'ów modyfikujące statystyki potworów (`Hexproof`, `Resistant`, `Armoured`, `Oppressive` itd.). | Częściowe (komentarz upstream wskazuje ręczne utrzymywanie pliku) |
| `src/Data/Bosses.lua`, `BossSkills.lua`, `Pantheons.lua` | Tabele Lua | Presety bossów, umiejętności bossów i panteonu. | **Legacy PoE1 carryover:** pliki w `v0.27.0` zawierają wciąż wpisy z PoE1 (`Shaper`, `Sirus`, `Maven`, `Venarius`, `Atziri`) — jawnie oznaczone statusem `legacy_carryover`. |
