# Prompty do Codexa

Wklejaj pojedyncze bloki w lokalnej sesji. Numery odpowiadają etapom roadmapy.

## 01 • Zacznij tutaj

```text
Przeczytaj AGENTS.md, STATE.md i docs/*.md. Zrealizuj E01 w tym katalogu. Zacznij od testów demo oraz wykrycia Pythona, Git, LuaJIT i PoB2 w systemie Windows. Nie zakładaj, że są zainstalowane. Sprawdź upstream PathOfBuildingCommunity/PathOfBuilding-PoE2, przypnij rewizję i zbadaj HeadlessWrapper.lua oraz testy. Przygotuj powtarzalny lokalny setup i działający mostek Python → Lua → PoB2 dla jednego XML. Korzystaj z local/fixtures/base.xml lub legalnego przykładu z testów upstream. Nie modyfikuj mojej instalacji gry ani PoB.
Dodaj komendy doctor, evaluate i benchmark, test poprawnego i błędnego XML, timeout i obsługę brakujących metryk. Zmierz 3 powtórzenia i 30 prób, raportuj czas startu, medianę, p95, liczbę sukcesów i błędów. Porównaj z local/reference.md. Jeśli brakuje referencji, zapisz instrukcję odczytu dokładnie tych samych pól w GUI i zostaw ten punkt otwarty. Nie udawaj wyników. Pracuj nad kodem, uruchom testy i zaktualizuj README oraz STATE.md. Bez płatnego API, bez uruchamiania nocnej sesji. Na koniec podaj jedno polecenie do sprawdzenia wyniku.
```

## 02 • Pierwsza optymalizacja

```text
Sprawdź dowody E01. Zrealizuj E02 zgodnie z protokołem. Wybierz jeden slot supportu, zamroź resztę buildu i porównaj minimum 3 legalne zamiany z bazą. Uzasadnij zgodność z konkretną wersją danych. Wykryj duplikaty, niespełnione wymagania oraz nieobsługiwane efekty. Dodaj test negatywny. Zapisz CSV, raport i eksport najlepszego wariantu, sprawdź ponowny import. Jeśli baza wygrywa, powiedz to. Zaktualizuj STATE.md.
```

## 03 • Silnik nocny

```text
Zrealizuj E03 według docs/ARCHITECTURE.md. Oddziel bazę demo od produkcyjnej. Dodaj lokalne run, status, stop, resume i raport oraz start z osobnego terminala Windows. Obsłuż limit czasu, pustą kolejkę, przerwanie procesu, wygasłe dzierżawy i ponowne uruchomienie. Nie powtarzaj pomiarów dla wypełnienia czasu. Testuj w bazie tymczasowej, z symulowanym zegarem i krótką próbą rzeczywistą. Sprawdź brak zależności od sieci i AI. Udokumentuj próbę 10 min i docelową komendę 8 h, długich prób teraz nie uruchamiaj. Wskaż niewykonane kontrole Windows. Zaktualizuj STATE.md.
```

## 04 • Wiedza o grze

```text
Wykonaj E04. Zacznij od danych z przypiętej wersji PoB2. Sprawdź warunki użycia. Zbuduj lokalny importer gemów, unikatów i pasywek. Zachowaj identyfikatory źródłowe, typy, tagi, warunki aktywacji i wersje. Oddziel mechaniki od opinii społeczności. Dodaj zapytania CLI, raport pokrycia, test powtórnego importu i różnic między migawkami. Nie pobieraj masowo stron. Aktualizuj STATE.md.
```

## 05 • Poszukiwanie synergii

```text
Wykonaj E05. Z danych E04 utwórz graf producentów i odbiorców efektów. Zachowaj źródło każdej relacji. Sprawdzaj warunki, limity i cooldowny. Wygeneruj 10 hipotez lub mniej, jeśli brakuje dowodów. Dla najlepszych wykonaj kontrolę baza/A/B/A+B i sprawdź jedną znaną interakcję. Zapisz odrzucone pomysły i wyjaśnij, czego PoB nie potwierdza.
```

## 06 • Optymalizator

```text
Wykonaj E06. Najpierw lokalne zamiany, potem mutacje i selekcja z zachowaniem różnorodności. Porównaj z losowaniem na tych samych limitach unikatowych ocen i seedach 42, 43, 44. Raportuj front Pareto, czas, błędy i rozrzut. Nie zakładaj przewagi ewolucji. Zapisuj stan generatora i sprawdź powtarzalność po wznowieniu.
```

## 07 • Generator

```text
Wykonaj E07. Przeczytaj config/profile.json. Generuj od co najmniej dwóch różnych baz. Maksymalnie dwa ręczne przyciski, bez minionów i trapów. Niepotwierdzony budżet traktuj jako scenariusz. Dla finalistów przygotuj eksport, przebieg zmian, porównanie map i bossa, słabe punkty, kolejność ulepszeń i krótki test w grze. Rozróżnij wynik PoB od obserwacji gracza.
```

## 08 • Panel

```text
Wykonaj E08. Dodaj panel na localhost obsługujący istniejące CLI. Pokaż stan kolejki, ostatni zapis, czas, błędy, najlepsze warianty oraz porównanie z bazą. Zamknięcie panelu nie może kończyć obliczeń. Przetestuj podwójny start, pauzę i wznowienie. Nie wystawiaj usługi do sieci.
```

## Powrót po przerwie

```text
Przeczytaj AGENTS.md, STATE.md i roadmapę. Sprawdź rzeczywisty stan kodu i testów. Dokończ pierwszy otwarty warunek bieżącego etapu. Nie powtarzaj zakończonych eksperymentów. Zaktualizuj dziennik i podaj następny krok.
```

## Poranna analiza po wdrożeniu E03

```text
Przeanalizuj ostatni lokalny raport. Sprawdź wersje, kompletność, błędy i podejrzane buffy. Wybierz do trzech wartych sprawdzenia wariantów. Podaj konkretne zmiany względem bazy oraz koszt i poziom dowodu. Zaproponuj kolejny eksperyment obalający najsilniejszą hipotezę. Nie uruchamiaj go.
```
