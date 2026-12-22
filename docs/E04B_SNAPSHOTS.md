# E04B | Lokalne migawki i analiza danych PoB2

## Praca w PowerShell

Po odtworzeniu przypiętego PoB2 uruchom `knowledge import`, aby utworzyć bazę. W istniejącej bazie `migrate` dodaje rejestr migawek. Ponowny import PoB2 uzupełnia relacje o szczegóły warunków z parsera.

```powershell
.\.venv\Scripts\python.exe -m exilemind knowledge import
.\.venv\Scripts\python.exe -m exilemind knowledge e04b migrate
.\.venv\Scripts\python.exe -m exilemind knowledge e04b audit --all
.\.venv\Scripts\python.exe -m exilemind knowledge e04b quality
.\.venv\Scripts\python.exe -m exilemind knowledge e04b missing legacy_carryover
.\.venv\Scripts\python.exe -m exilemind knowledge e04b mechanics spirit
.\.venv\Scripts\python.exe -m exilemind knowledge e04b relationships 'gem:Metadata/Items/Gems/SkillGemFireball'
.\.venv\Scripts\python.exe -m exilemind knowledge e04b synergies Fireball
.\.venv\Scripts\python.exe -m exilemind knowledge e04b loops 'gem:Metadata/Items/Gems/SkillGemFireball'
.\.venv\Scripts\python.exe -m exilemind knowledge e04b stats FireDamage
.\.venv\Scripts\python.exe -m exilemind knowledge e04b character tests/fixtures/upstream_poe2_fireball.xml --simulate
```

Wyniki są w JSON. Jeżeli nazwa encji jest niejednoznaczna, użyj jej `entity_id` z `knowledge search`. Dla `synergies` możesz podać dwie encje, aby porównać wspólne statystyki i ograniczenia. Ścieżki, kandydaci do synergii i cykle są hipotezami. `character` pokazuje dopasowane i niejednoznaczne elementy z XML, a `--simulate` dodaje pomiar dla scenariusza PoB2. Panel lokalny udostępnia widoki grafu, mechanik, źródeł i jakości w zakładce Knowledge Base.

## Format migawki

Plik JSON zawiera pola `schema_version` (liczba `1`), `kind`, `source`, `version`, `game_version`, `observed_utc`, `license` i tablicę `records`. Dla CSV użyj nagłówków z tabeli i oddzielnego manifestu JSON z tymi samymi metadanymi co plik JSON, z pominięciem pola `records`. Używaj UTF-8. `observed_utc` oznacza czas obserwacji w UTC, np. `2026-01-01T00:00:00Z`. Podaj wersję gry z wybranego źródła, identyfikator lub adres źródła oraz warunki wykorzystania danych.

| `kind` | Klucz rekordu | Pozostałe pola |
|---|---|---|
| `affix_weights` | `affix_id,domain,tag` | `weight` — nieujemna liczba całkowita |
| `boss_profiles` | `boss_id,difficulty,stat,unit` | `value` — skończona liczba w podanej jednostce |
| `prices` | `item_id,league,currency` | `price` — nieujemna skończona liczba |
| `mechanics` | `mechanic_id` | `description,category` — tekst |
| `descriptions` | `entity_id,language` | `description` — tekst |
| `patch_notes` | `entry_id` | `text` — tekst |

```powershell
.\.venv\Scripts\python.exe -m exilemind knowledge e04b snapshot-import local/affix_weights.json
.\.venv\Scripts\python.exe -m exilemind knowledge e04b snapshot-import local/prices.csv local/prices.manifest.json
.\.venv\Scripts\python.exe -m exilemind knowledge e04b sources
.\.venv\Scripts\python.exe -m exilemind knowledge e04b sources prices 'wersja-z-manifestu'
$snapshotId = 'identyfikator-z-wyniku-importu'
.\.venv\Scripts\python.exe -m exilemind knowledge e04b snapshot-rollback $snapshotId
```

Zapytanie o wartości wymaga dokładnej wersji gry. Pokazuje najnowsze twierdzenia każdego źródła dla danego klucza, z datą, wersją i flagą konfliktu. Próg oznaczenia `stale` wynosi 2 dni dla cen, 90 dni dla wag i profili bossów oraz 180 dni dla pozostałych typów. Wycofanie migawki usuwa ją z bieżących wyników i zachowuje historię. Powtórny import identycznej migawki jest idempotentny.

Lokalna baza jest zasilona danymi z PoB2 v0.27.0 i historyczną migawką wag różdżek. Poza zakresem zaimportowanych migawek wartości zwracają `unknown`.

## Pierwsza migawka wag | Wands, patch 0.5.0

Zapisano `local/affix_weights.json` z danymi POE2_HTC przypiętymi do rewizji `e23ba68d62d14086630c6263229490575c9c830e`. Zestaw łączy strukturę RePoE-fork z wagami `DropChance` z poe2db. W tej rewizji dla katalogu `0.5.0` wagi znajdują się w `mods.json`, a przynależność do puli w `base_items.json`. Projekt źródłowy deklaruje AGPL-3.0. Surowe pliki i migawka są przechowywane lokalnie. [Przypięty katalog danych](https://github.com/Dboire9/POE2_HTC/tree/e23ba68d62d14086630c6263229490575c9c830e/data/patches/0.5.0), [licencja źródła](https://github.com/Dboire9/POE2_HTC/blob/e23ba68d62d14086630c6263229490575c9c830e/LICENSE).

Do importu wybrano wyłącznie `items[id=Wands].pools.normal`. Zachowano identyfikatory źródłowe w `affix_id`, klasę `Wands` w `domain` oraz kontekst poziomu i nazwę tieru w `tag` (`normal:<prefix|suffix>:ilvl:<poziom>:<nazwa>`). Data `2026-07-04` pochodzi z pola `generated`. Do formatu UTC wpisano początek tej doby, ponieważ źródło podaje datę bez godziny.

Zaimportowano 185 tierów 29 afiksów, w tym 84 tiery prefiksów i 101 tierów sufiksów. Suma wag prefiksów wyniosła 41 400, a sufiksów 73 000. Obie sumy zgadzają się z historycznym porównaniem autora POE2_HTC z Craft of Exile. Zweryfikowano sumy i kompletność zapisu tej puli. Status wpisów to `external_claim`, a bieżąca świeżość to `stale`. [Porównanie źródła z Craft of Exile](https://github.com/Dboire9/POE2_HTC/blob/e23ba68d62d14086630c6263229490575c9c830e/docs/validation.md#external-cross-check-round-2--amulets--bows--body-armour-2026-07-11).

```powershell
.\.venv\Scripts\python.exe -m exilemind knowledge e04b sources affix_weights 0.5.0
```

Wynik CLI ma limit 100 kluczy i sygnalizuje `truncated` dla tej migawki. Odczyt z limitem 500 przez `SnapshotStore.values` potwierdził zgodność wszystkich 185 rekordów z plikiem. Identyfikator migawki to `cd5806e63af6dec98985852b6ef28929b19fffccf6191d5daa32685d7ea2432c`, a SHA-256 pliku to `a5cf631f7b9ab2aacbe57d013ff8ca1d8e3374787e36e3da5fd6e93b35f5a659`.

## Sprawdzone źródła do dalszej pracy

- Wagi afiksów. POE2_HTC opisuje wersjonowane pule społecznościowe z poe2db, korekty wag i porównania z Craft of Exile dla wybranych typów przedmiotów. Przed importem trzeba uwzględnić korekty i zweryfikować warunki wykorzystania danych źródłowych. [Dokumentacja danych POE2_HTC](https://github.com/Dboire9/POE2_HTC/blob/main/docs/data-layer.md)
- Profile bossów. ExileData publikuje pliki potworów i obszarów z numerem patcha oraz sumami SHA-256. Profil wymaga potwierdzenia połączenia bossa, obszaru i poziomu trudności oraz jednostki każdego parametru. [Dokumentacja eksportów ExileData](https://docs.exiledata.dev/downloads)
- Ceny. Publiczny interfejs poe.ninja podaje identyfikator ligi i estymaty cen. Przypisanie migawki do patcha wymaga osobnego potwierdzenia wersji gry z chwili obserwacji. [Dokumentacja API poe.ninja](https://poe.ninja/docs/api)
