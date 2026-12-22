# Protokół eksperymentu

1. Zapisz hipotezę i warunek jej obalenia przed pomiarem. Zamroź wersje, profil, przeciwnika, skille i XML. Zmiana patcha wymaga nowej serii.
2. Ustal bazę z GUI. Porównuj tę samą umiejętność, liczbę instancji i rodzaj DPS. Dopuszczalny błąd to zaokrąglenie wyświetlanego pola. Wyjaśnij większe rozbieżności. Powtórz pomiar trzy razy.
3. Zmierz osobno mapy, długą walkę z bossem bez efektów wymagających zabójstwa i krótkie okno burst. Oznacz ręcznie włączone efekty, czas działania i źródło ich odnawiania. Nie wyprowadzaj szybkości map z DPS.
4. Najpierw legalność i wykonalność. Sprawdź obrażenia, koszt zasobów na sekundę, regenerację, odporności, maksymalne przeżywalne trafienie według typu i ręczne czynności. Nie traktuj EHP jako jedynej miary. W przypadku braków oznacz ograniczenie.
5. Oceniaj względem bazy. Zmiana procentowa = 100 × (wariant − baza) / baza. Dla bazy równej zero podaj różnicę bezwzględną. Ceny z lokalnego CSV wymagają daty, ligi, waluty i źródła. Nieznana cena wyklucza deklarację zgodności z budżetem.
6. Zostaw warianty niezdominowane. Wariant odpada, jeśli inny jest co najmniej równie dobry w każdej porównywanej metryce i lepszy w jednej. Nie porównuj różnych scenariuszy ani niepełnych zestawów pól. Eksperymentalne wyniki raportuj osobno.
7. Zweryfikuj finalistów w świeżym procesie z eksportu. Status dowodu — hipoteza, pomiar PoB, zgodność z GUI, test gracza. Zapisuj również wyniki negatywne.

## Szablon raportu

- ID, data UTC, patch, wersja PoB, seed, profil, hash wejścia i ścieżka eksportu
- Hipoteza, warunek obalenia i jedyna planowana zmiana
- Liczba prób, błędy według przyczyny, czas, pokrycie przestrzeni
- Tabela baza / kandydat / różnica / jednostka / scenariusz
- Warunki utrzymania efektów, ceny i brakujące dane
- Werdykt, poziom dowodu, następny test

W grze porównaj te same warunki i ustawienia postaci. Zapisz czas przejścia, zgony i problemy z zasobami w kilku powtórzeniach. Zmienność map opisz w uwagach.
