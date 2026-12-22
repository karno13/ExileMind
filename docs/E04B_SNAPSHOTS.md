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

Lokalna baza jest zasilona danymi z PoB2 v0.27.0. Import migawek sprawdzono na jawnie syntetycznych danych w tymczasowych bazach testowych. Do uzupełnienia E04B potrzebne są wiarygodne eksporty z wagami, profilami bossów i cenami. Do czasu ich zaimportowania zapytania o te wartości zwracają `unknown`.

## Sprawdzone źródła do dalszej pracy

- Wagi afiksów. POE2_HTC opisuje wersjonowane pule społecznościowe z poe2db, korekty wag i porównania z Craft of Exile dla wybranych typów przedmiotów. Przed importem trzeba uwzględnić korekty i zweryfikować warunki wykorzystania danych źródłowych. [Dokumentacja danych POE2_HTC](https://github.com/Dboire9/POE2_HTC/blob/main/docs/data-layer.md)
- Profile bossów. ExileData publikuje pliki potworów i obszarów z numerem patcha oraz sumami SHA-256. Profil wymaga potwierdzenia połączenia bossa, obszaru i poziomu trudności oraz jednostki każdego parametru. [Dokumentacja eksportów ExileData](https://docs.exiledata.dev/downloads)
- Ceny. Publiczny interfejs poe.ninja podaje identyfikator ligi i estymaty cen. Przypisanie migawki do patcha wymaga osobnego potwierdzenia wersji gry z chwili obserwacji. [Dokumentacja API poe.ninja](https://poe.ninja/docs/api)
