"""CSV з базою компаній (leads.csv): дописування і перевірка дублікатів."""

import csv
from pathlib import Path

from lead_finder.leads.extract import domain_of, norm_url


FIELDS = ["name", "website", "domain", "emails", "phones", "telegram", "instagram",
          "facebook", "linkedin", "address", "rating", "reviews", "source", "status", "notes"]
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


def write_rows(path: Path, leads: list[dict]) -> None:
    new_file = not path.exists()
    with path.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        if new_file:
            w.writeheader()
        for lead in leads:
            row = dict(lead)
            for k in SET_FIELDS:
                row[k] = ", ".join(sorted(lead.get(k) or []))
            row["domain"] = domain_of(norm_url(lead.get("website", "")))
            w.writerow(row)
