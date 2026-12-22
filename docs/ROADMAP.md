# Kolejność wdrażania

| Etap | Rezultat | Warunek ukończenia |
|---|---|---|
| E00 | Demo kolejki | 3 testy i wznowienie 25 → 100. Wykonane na Linuxie |
| E01 | PoB2 z Pythona | Powtarzalny odczyt jednego XML, zgodność z GUI i raport z benchmarku |
| E02 | Porównanie supportów | Baza i co najmniej 3 legalne zamiany, odrzucenie niedozwolonej, powtarzalny eksport zwycięzcy |
| E03 | Nocne obliczenia | Próba 60 s i 10 min, zatrzymanie, awaria, wznowienie, brak duplikatów i działania offline po zamknięciu VS Code |
| E04A | Baza wiedzy PoB2 (`knowledge.sqlite3`) | Lokalny import 29 kategorii i relacji z przypiętego `vendor/pob2`, migracje + FTS5, wersjonowanie i `diff`, CLI `knowledge` (`--json`), zakładka Knowledge Base w panelu oraz pełna walidacja (`Ukończony`) |
| E04B | Zewnętrzne snapshoty wiedzy offline ([instrukcja](E04B_SNAPSHOTS.md)) | Importer, audyt i widoki grafu działają. Do zamknięcia etapu potrzebne są zweryfikowane migawki wag afiksów, profili bossów PoE2 i cen CSV/JSON |
| E05 | Odkrywanie synergii | Graf relacji i diagnostyka problemów postaci, test A/B/A+B, odrzucenie fałszywej pętli, walidacja znanej interakcji |
| E06 | Optymalizacja | Porównanie local search i algorytmu ewolucyjnego z losowaniem przy identycznym budżecie ocen i 3 seedach |
| E07 | Generator i raport | Legalne warianty z więcej niż jednego archetypu, eksport kontrolny, raport i test w grze |
| E08 | Panel lokalny | Start, stan, pauza, raport i wznowienie przez ten sam silnik co CLI, dostęp tylko na localhost |

Najważniejsza decyzja po E01 — jeśli PoB nie obsługuje konkretnej mechaniki, zacznij od wspieranej umiejętności. Zachowaj listę wyłączeń. Gdy nie da się uruchomić PoB, możesz rozwijać importer, ale wyniki syntetyczne nie zamykają E01.
