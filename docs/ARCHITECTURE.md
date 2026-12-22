# Docelowa architektura

Obecny main.py to izolowany test kolejki. Kod produkcyjny rozwijaj w exilemind/ i używaj osobnej bazy local/research.sqlite3.

## Przepływ danych

1. Importer tworzy migawkę danych i manifest z wersją gry, źródłem, czasem UTC, wersją parsera, sumą pliku i zasadami ponownego użycia. Oddziel pobieranie od pracy offline.
2. Planner bierze profil i eksport XML. Generuje jawne zmiany względem bazy. Validator sprawdza wymagania, zgodność gemów, limity, zasoby i liczbę przycisków. Niepewne przypadki oznacza do przeglądu.
3. Runner pobiera zadania z SQLite. Adapter Python uruchamia lokalny proces Lua z przypiętą wersją [PoB2](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2). Zbadaj src/HeadlessWrapper.lua w wybranej rewizji, zależności i testy upstream. Nie zakładaj gotowego interfejsu JSON. Własny mostek pisz poza kopią upstream.
4. Początkowo jeden proces na pomiar z limitem czasu. Przejdź do trwałych procesów dopiero po porównaniu A→B→A z izolowanymi wynikami. Oddziel logi od protokołu, uruchamiaj bez shell=True.
5. Reporter czyta zapisane dane, generuje lokalny Markdown i CSV. Panel i MCP dopiero po ustabilizowaniu CLI.

## Kontrakt adaptera

Wejście obejmuje identyfikator eksperymentu, hash XML, wersje PoB i danych, główną umiejętność, scenariusz, listę zmian i seed. Wyjście obejmuje status, metryki z jednostkami i nazwami pól PoB, ostrzeżenia, czas, log błędu i hash eksportu. Statusy ok, unsupported, invalid, timeout, error. Nie mieszaj obrażeń jednego trafienia i DPS. Brak pola zapisz jako null.

## Trwałość i limity

- runs zawiera profil, wersje, seed, budżet czasu i stan generatora. jobs ma unikatowy klucz z kanonicznego wejścia, status, liczbę prób i termin dzierżawy. results wiąże pomiar z zadaniem. evidence przechowuje źródła i status weryfikacji.
- Jeden koordynator zapisuje do SQLite. Pobranie zadania w krótkiej transakcji, obliczenie poza nią, wynik i zakończenie w jednej transakcji. Po awarii odzyskaj wygasłe dzierżawy. Maksymalnie dwie ponowne próby błędów przejściowych. Nie powtarzaj błędów walidacji.
- Czas mierz zegarem monotonicznym i zapisuj zużyty budżet. Po wznowieniu odejmij czas już wykorzystany. Przerwij pobieranie po osiągnięciu limitu. Ogranicz końcowy czas domknięcia i zamknij własne procesy potomne.
- Dla Windows przewidź start z osobnego terminala poza VS Code, PID, log, status i plik żądania stop. Uśpiony komputer nie liczy. Sprawdź zachowanie po zamknięciu edytora. Nie modyfikuj ustawień zasilania automatycznie.
