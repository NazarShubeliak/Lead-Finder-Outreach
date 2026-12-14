"""Дані для інтерфейсу: черги листів баз, кандидати на сьогодні, статистика.

Кожен рядок черги несе поле _base (з якої він бази), тож save_row пише в правильний файл.
"""

import threading
from collections import Counter
from datetime import datetime, timedelta

from lead_finder import paths
from lead_finder.outreach import config, prepare, store


QUEUE_LOCK = threading.Lock()  # черга пишеться з інтерфейсу і з потоку надсилання


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def row_key(r: dict) -> tuple:
    return (r.get("name") or "").lower(), r.get("website") or ""


def read_queue(base: str) -> list[dict]:
    rows = store.read_queue(base)
    store.ensure_priority(rows)
    for r in rows:
        r["_base"] = base
    return rows


def read_all_queues() -> list[dict]:
    return [r for base in paths.list_bases() for r in read_queue(base)]


def save_row(r: dict, **fields) -> None:
    """Оновлює один рядок черги у файлі, не чіпаючи решту.

    Перечитує файл перед записом, тож зміни з інших розділів (і з потоку надсилання) не губляться.
    """
    r.update(fields)
    base = r["_base"]
    with QUEUE_LOCK:
        fresh = store.read_queue(base)
        key = row_key(r)
        for f in fresh:
            if row_key(f) == key:
                f.update({k: r.get(k, "") for k in store.FIELDS})
                break
        else:
            fresh.append(r)
        try:
            store.write_queue(fresh, base)
        except PermissionError:
            raise RuntimeError(f"Не вдалося зберегти {paths.queue_file(base)}: файл відкритий в іншій програмі "
                               f"(Excel?). Закрий його і повтори.") from None


def wants_send(r: dict) -> bool:
    return (r.get("send") or "yes").strip().lower() == "yes"


def new_letter_candidates(rows: list[dict]) -> list[dict]:
    # Компанії з Telegram — в кінець: їм краще написати в Telegram, а листи спершу тим,
    # з ким інакше не зв'язатись. Одна компанія — один канал.
    pool = [r for r in rows if r.get("status") == "pending" and wants_send(r) and r.get("email")]
    return sorted(pool, key=lambda r: (bool(r.get("telegram")), -int(r.get("priority") or 0)))


def followup_candidates(rows: list[dict]) -> list[dict]:
    cutoff = datetime.now() - timedelta(days=config.FOLLOWUP_DAYS)
    out = []
    for r in rows:
        if r.get("status") != "sent" or r.get("followup_at") or not r.get("sent_at") or not r.get("message_id"):
            continue
        try:
            if datetime.fromisoformat(r["sent_at"]) <= cutoff:
                out.append(r)
        except ValueError:
            pass
    return out


def tg_done_today(rows: list[dict]) -> list[dict]:
    return [r for r in rows if (r.get("tg_status") or "") == f"sent {today_str()}"]


def tg_pool(rows: list[dict]) -> list[dict]:
    return store.by_priority([r for r in rows if r.get("telegram") and r.get("status") == "pending" and wants_send(r)])


def sent_today(rows: list[dict]) -> int:
    return sum(1 for r in rows if (r.get("sent_at") or "").startswith(today_str()))


def collect_stats(base: str, tg_per_day: int) -> dict:
    """Статистика вибраної бази. sent_today, waiting_all, replied_all — по всіх базах."""
    leads = store.read_csv(paths.leads_file(base))
    all_rows = read_all_queues()
    rows = [r for r in all_rows if r["_base"] == base]
    known = ({r["email"].lower() for r in all_rows if r.get("email")}  # як store.known_contacts(), без перечитування
             | {(r.get("name") or "").lower() for r in all_rows}) - {""}
    unprepared = 0
    for l in leads:
        if l.get("status") != "ok":
            continue
        em = prepare.pick_email(l.get("emails", ""))
        if not (em or l.get("telegram")):
            continue
        if (em and em.lower() in known) or (l.get("name") or "").lower() in known:
            continue
        unprepared += 1
    lst = Counter(l.get("status", "") for l in leads)
    done_tg = len(tg_done_today(rows))
    return {
        "leads": len(leads),
        "leads_email": sum(1 for l in leads if l.get("emails")),
        "leads_tg": sum(1 for l in leads if l.get("telegram")),
        "leads_no_contacts": lst.get("no contacts", 0),
        "leads_unreachable": lst.get("site unreachable", 0),
        "unprepared": unprepared,
        "queue": len(rows),
        "status": Counter(r.get("status") for r in rows),
        "new": len(new_letter_candidates(rows)),
        "followup": len(followup_candidates(rows)),
        "sent_today": sent_today(all_rows),  # денний ліміт спільний: скринька одна
        "waiting_all": sum(1 for r in all_rows if r.get("status") in ("sent", "followed_up")),
        "replied_all": sum(1 for r in all_rows if r.get("status") == "replied"),
        "tg_done_today": done_tg,
        "tg_todo": min(len(tg_pool(rows)), max(0, tg_per_day - done_tg)),
        "tg_pool": len(tg_pool(rows)),
    }
