"""CSV з компаніями бази (data/bases/<база>/leads.csv): дописування і перевірка дублікатів."""

import csv
from pathlib import Path

from lead_finder.leads.extract import domain_of, norm_url


FIELDS = ["name", "website", "domain", "emails", "phones", "telegram", "instagram",
          "facebook", "linkedin", "address", "city", "country", "rating", "reviews", "source", "status", "notes"]
SET_FIELDS = ("emails", "phones", "telegram", "instagram", "facebook", "linkedin")


def existing_domains(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {row.get("domain", "") for row in csv.DictReader(f)} - {""}


def existing_names(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {(row.get("name") or "").lower() for row in csv.DictReader(f)} - {""}


def upgrade_header(path: Path) -> list[str]:
    """Додає у файл нові колонки (city, country), якщо він створений старішою версією.

    Повертає колонки файлу: спершу FIELDS, далі ті, що ти додав сам (їх не чіпаємо).
    """
    if not path.exists():
        return list(FIELDS)
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        rows = list(reader) if set(FIELDS) - set(header) else None
    fieldnames = FIELDS + [h for h in header if h not in FIELDS]
    if rows is not None:
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)
        tmp.replace(path)  # атомарно: якщо щось впаде, старий файл лишиться цілим
        return fieldnames
    return header


def write_rows(path: Path, leads: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    fieldnames = upgrade_header(path)
    with path.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        if new_file:
            w.writeheader()
        for lead in leads:
            row = dict(lead)
            for k in SET_FIELDS:
                row[k] = ", ".join(sorted(lead.get(k) or []))
            row["domain"] = domain_of(norm_url(lead.get("website", "")))
            w.writerow(row)
