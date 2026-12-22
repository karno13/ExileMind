"""GUI reference comparison and exact step-by-step GUI verification instructions (docs/RESEARCH_PROTOCOL.md)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from exilemind.adapter import EvaluationResult
from exilemind.paths import GUI_INSTRUCTIONS_MD, POB2_RUNTIME_DIR, USER_REFERENCE_MD

# Display rounding tolerances matching PoB2 BuildDisplayStats.lua format strings.
FIELD_ROUNDING_TOLERANCE: dict[str, float] = {
    "TotalDPS": 0.15,          # fmt = ".1f"
    "CombinedDPS": 0.15,       # fmt = ".1f"
    "FullDPS": 0.15,           # fmt = ".1f"
    "AverageHit": 0.15,        # fmt = ".1f"
    "IgniteDPS": 0.15,         # fmt = ".1f"
    "Speed": 0.015,            # fmt = ".2f"
    "ManaCost": 0.5,           # fmt = "d"
    "ManaRegenRecovery": 0.15, # fmt = ".1f"
    "Life": 0.5,               # fmt = "d"
    "Mana": 0.5,               # fmt = "d"
    "EnergyShield": 0.5,       # fmt = "d"
    "Spirit": 0.5,             # fmt = "d"
    "SpiritUnreserved": 0.5,   # fmt = "d"
    "TotalEHP": 1.0,           # fmt = ".0f"
    "PhysicalMaximumHitTaken": 1.0,
    "FireResist": 0.5,
    "ColdResist": 0.5,
    "LightningResist": 0.5,
    "ChaosResist": 0.5,
    "Str": 0.5,
    "Dex": 0.5,
    "Int": 0.5,
}


def parse_reference_markdown(reference_path: Path) -> dict[str, float]:
    """Parse `Field: number` bullets or `| Field | number |` table rows from local/reference.md."""
    text = reference_path.read_text(encoding="utf-8")
    parsed: dict[str, float] = {}
    bullet_re = re.compile(r"^\s*[-*]\s*`?([A-Za-z][A-Za-z0-9_]*)`?\s*:\s*([+-]?\d+(?:[.,]\d+)?)")
    table_re = re.compile(r"^\s*\|\s*`?([A-Za-z][A-Za-z0-9_]*)`?\s*\|\s*([+-]?\d+(?:[.,]\d+)?)\s*\|")
    for line in text.splitlines():
        m = bullet_re.match(line) or table_re.match(line)
        if m:
            key = m.group(1)
            val_str = m.group(2).replace(",", ".")
            parsed[key] = float(val_str)
    return parsed


def compare_with_reference(
    result: EvaluationResult,
    reference_path: Path = USER_REFERENCE_MD,
) -> dict[str, Any]:
    """Compare headless result against local/reference.md without ever faking missing data."""
    if not reference_path.is_file():
        return {
            "status": "open_missing_reference",
            "reference_path": str(reference_path),
            "compared_fields": 0,
            "mismatches": [],
            "details": [],
            "note": (
                "local/reference.md does not exist yet. GUI parity remains OPEN per PROMPTS.md/01 "
                "and docs/RESEARCH_PROTOCOL.md (no synthetic substitute inserted)."
            ),
        }

    expected_map = parse_reference_markdown(reference_path)
    if not expected_map:
        return {
            "status": "open_empty_reference",
            "reference_path": str(reference_path),
            "compared_fields": 0,
            "mismatches": [],
            "details": [],
            "note": "local/reference.md exists but contains no parseable metric entries.",
        }

    details: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []
    for field_name, gui_val in expected_map.items():
        headless_val = result.metric_value(field_name)
        tol = FIELD_ROUNDING_TOLERANCE.get(field_name, 0.15)
        if headless_val is None:
            row = {
                "pob_field": field_name,
                "gui_value": gui_val,
                "headless_value": None,
                "abs_diff": None,
                "tolerance": tol,
                "matched": False,
            }
            details.append(row)
            mismatches.append(row)
        else:
            diff = abs(headless_val - gui_val)
            ok = diff <= tol
            row = {
                "pob_field": field_name,
                "gui_value": gui_val,
                "headless_value": round(headless_val, 6),
                "abs_diff": round(diff, 6),
                "tolerance": tol,
                "matched": ok,
            }
            details.append(row)
            if not ok:
                mismatches.append(row)

    return {
        "status": "matched" if not mismatches else "mismatch",
        "reference_path": str(reference_path),
        "compared_fields": len(details),
        "mismatches": mismatches,
        "details": details,
    }


def write_gui_verification_instructions(
    result: EvaluationResult,
    xml_path: Path,
    output_path: Path = GUI_INSTRUCTIONS_MD,
) -> Path:
    """Write exact step-by-step instructions to read the identical fields in PoB2 GUI."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    gui_exe = POB2_RUNTIME_DIR / "Path of Building-PoE2.exe"
    bs = result.build_summary

    guide_fields = [
        "TotalDPS",
        "CombinedDPS",
        "FullDPS",
        "AverageHit",
        "IgniteDPS",
        "Speed",
        "ManaCost",
        "ManaRegenRecovery",
        "Life",
        "Mana",
        "Spirit",
        "SpiritUnreserved",
        "Str",
        "Dex",
        "Int",
        "TotalEHP",
        "PhysicalMaximumHitTaken",
        "FireResist",
        "ColdResist",
        "LightningResist",
        "ChaosResist",
    ]

    table_rows = []
    template_lines = []
    for f in guide_fields:
        m = result.metrics.get(f) or {}
        val = m.get("value")
        label = m.get("gui_label", f)
        unit = m.get("unit", "")
        val_str = "null" if val is None else f"{val:.4f}"
        table_rows.append(f"| `{f}` | **{label}** | `{val_str}` | `{unit}` |")
        template_lines.append(f"- {f}: <WPISZ_WARTOŚĆ_Z_GUI>")

    content = f"""# Instrukcja ręcznej weryfikacji GUI PoB2 dla `local/reference.md` (Punkt otwarty E01)

Ponieważ plik `local/reference.md` nie został jeszcze utworzony przez użytkownika, punkt porównania z GUI pozostaje **jawnie otwarty** (zgodnie z `AGENTS.md` i `PROMPTS.md` 01 nie wstawiono wyników zastępczych).

## 1. Zamrożone parametry pomiaru Headless (`E01`)

- **Wersja PoB2:** `{result.pob_version}` (commit `{result.pob_commit}`)
- **Wersja drzewka / danych:** `{result.data_version}`
- **Plik wejściowy XML:** `{xml_path}`
- **SHA-256 wejścia:** `{result.input_xml_hash}`
- **Klasa / Ascendancy / Poziom:** `{bs.get('class_name')}` / `{bs.get('ascendancy_name')}` / poziom `{bs.get('character_level')}`
- **Główna grupa gniazd (`Main Skill`):** Grupa `#{bs.get('main_socket_group')}` → umiejętność **`{bs.get('active_skill_name')}`**
- **Scenariusz:** `{result.scenario}` (dokładnie stan zapisany w XML, bez nadpisań)

## 2. Jak otworzyć dokładnie tę samą wersję GUI i ten sam plik XML

1. Uruchom dokładnie tę samą wersję PoB2 GUI (`v0.27.0`), np. z lokalnej kopii w `vendor` (bez aktualizacji online!):
   `{gui_exe}`
2. Skopiuj plik `{xml_path}` do folderu buildów PoB2 (`Dokumenty\\Path of Building (PoE2)\\Builds\\`) **lub** otwórz jego zawartość i zaimportuj w zakładce **Import/Export Build**.
3. W lewym panelu bocznym upewnij się, że:
   - `Main Skill` wskazuje grupę **`#{bs.get('main_socket_group')}` (`{bs.get('active_skill_name')}`)**.
   - W zakładce **Configuration** nie zmieniasz żadnych pól po wczytaniu buildu.
4. Uwaga dotycząca zaokrągleń w GUI (`BuildDisplayStats.lua`):
   - Jeśli masz włączone skracanie liczb (np. `1.2K`), wyłącz *Decimal / Compact formatting* lub najedź kursorem na statystykę w zakładce **Calcs**, aby odczytać wartość z dokładnością do `.1f` / `.2f`.
   - `Hit DPS` w lewym panelu odpowiada polu `TotalDPS`, natomiast `Average Hit` odpowiada obrażeniom pojedynczego trafienia (`AverageHit`) — nie mieszaj tych dwóch wierszy.

## 3. Odczytane wartości Headless PoB2 i odpowiadające im etykiety w lewym panelu GUI

| Pole PoB2 (`mainOutput`) | Etykieta w lewym panelu GUI | Wartość Headless | Jednostka |
|---|---|---|---|
{chr(10).join(table_rows)}

## 4. Szablon do skopiowania jako `local/reference.md`

Po odczytaniu liczb z ekranu GUI zapisz plik `local/reference.md` w poniższym formacie i uruchom ponownie:
`.\\.venv\\Scripts\\python.exe -m exilemind evaluate`

```markdown
# Odczyt referencyjny z GUI PoB2 ({result.pob_version})

{chr(10).join(template_lines)}
```
"""
    output_path.write_text(content, encoding="utf-8")
    return output_path
