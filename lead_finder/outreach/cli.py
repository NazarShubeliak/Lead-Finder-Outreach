"""Outreach з термінала: python -m lead_finder.outreach <команда> [--base НАЗВА]

  prepare            скласти листи з бази компаній -> черга бази (переглянь і поправ!)
  send --limit 20    надіслати наступні N листів бази (за замовчуванням тестовий режим)
  check              перевірити вхідні: хто відповів (усі бази)
  followup           одне нагадування тим, хто мовчить 4+ днів
  daily              все за раз (те саме, що scripts/run.sh)
  bases              список баз

--base можна не вказувати, якщо база одна. Денний ліміт спільний для всіх баз: скринька одна.

Налаштування: .env (SMTP_*, IMAP_*, SENDER_*), див. .env.example
"""

import argparse
import asyncio
import os
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from lead_finder import paths
from lead_finder.console import utf8_console
from lead_finder.outreach import config, mailer, prepare, store, templates
from lead_finder.outreach.telegram import tg_notify


# ---------- перевірка листів людиною ----------

def open_in_editor(subject: str, body: str) -> tuple[str, str]:
    """Відкриває лист у редакторі (Windows: Блокнот, інакше $EDITOR або nano) і повертає зміни."""
    editor = os.getenv("EDITOR") or ("notepad" if os.name == "nt" else "nano")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(f"Subject: {subject}\n\n{body}")
        path = f.name
    try:
        subprocess.call([editor, path])
        text = Path(path).read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    finally:
        os.unlink(path)
    first, _, rest = text.partition("\n")
    if first.lower().startswith("subject:"):
        return first[8:].strip(), rest.lstrip("\n").rstrip()
    return subject, text.rstrip()


def ask(prompt: str, options: str) -> str:
    while True:
        print(prompt, end="", flush=True)
        try:
            ans = input().strip().lower()[:1]
        except EOFError:
            return "q"
        if ans and ans in options:
            return ans
        print(f"   Введи одну з літер: {', '.join(options)}", flush=True)


def review(rows: list[dict], limit: int, make, on_edit, on_skip, save) -> list[dict]:
    """Показує листи по одному. Повертає схвалені (не більше limit)."""
    approved = []
    total_left = len(rows)
    for i, row in enumerate(rows):
        if len(approved) >= limit:
            break
        msg = make(row)
        print("\n" + "=" * 70)
        print(f"[{len(approved) + 1}/{limit}]  {row.get('name', '')}  (priority {row.get('priority', '-')}, "
              f"ще в черзі: {total_left - i - 1})")
        if row.get("website"):
            print(f"Сайт: {row['website']}")
        print(f"To: {row['email']}\nSubject: {msg['Subject']}\n")
        print(msg.get_content().rstrip())
        print("=" * 70, flush=True)

        while True:
            a = ask("[y] надіслати  [e] редагувати  [s] пропустити назавжди  [l] пізніше  [q] стоп > ", "yeslq")
            if a == "e":
                subj, body = open_in_editor(str(msg["Subject"]), msg.get_content().rstrip())
                on_edit(row, subj, body)
                save()
                msg = make(row)
                print(f"\nSubject: {msg['Subject']}\n\n{msg.get_content().rstrip()}\n", flush=True)
                continue
            break
        if a == "y":
            approved.append(row)
        elif a == "s":
            on_skip(row)
            save()
        elif a == "q":
            break
        # "l" — просто йдемо далі, рядок лишається в черзі
    print(f"\n✔ Схвалено: {len(approved)}", flush=True)
    return approved

# ---------- команди ----------

def cmd_prepare(args) -> None:
    asyncio.run(prepare.prepare_queue(paths.resolve_base(args.base)))


def cmd_rerender(args) -> None:
    """Перегенерувати subject/body/tg_text після ручних правок short_name / services."""
    n = prepare.rerender(paths.resolve_base(args.base))
    print(f"✅ Оновлено тексти для {n} листів")


def cmd_send(args) -> int:
    base = paths.resolve_base(args.base)
    queue = store.read_queue(base)
    store.ensure_priority(queue)
    todo = store.by_priority([r for r in queue if r["status"] == "pending"
                              and r["send"].strip().lower() == "yes" and r["email"]])

    def on_sent(res):
        if res:
            row, msg = res
            row.update(status="sent", sent_at=datetime.now().isoformat(timespec="minutes"),
                       message_id=msg["Message-ID"])
        store.write_queue(queue, base)  # зберігаємо після кожного листа

    make = lambda r: mailer.build(r["email"], r["subject"], r["body"], lang=templates.lang_of(r))

    def on_edit(r, subj, body):
        r["subject"], r["body"] = subj, body

    def on_skip(r):
        r["send"] = "no"

    reviewer = None
    if not getattr(args, "yes", False):
        reviewer = lambda rows: review(rows, args.limit, make, on_edit, on_skip,
                                       lambda: store.write_queue(queue, base))
    n = mailer.send_batch(todo, make, args.live, args.limit, on_sent, reviewer)
    if args.live:
        print(f"✅ Надіслано {n}. У черзі бази «{base}» ще {len(todo) - n}.")
    return n


def cmd_followup(args) -> int:
    base = paths.resolve_base(args.base)
    queue = store.read_queue(base)
    cutoff = datetime.now() - timedelta(days=config.FOLLOWUP_DAYS)
    todo = [r for r in queue if r["status"] == "sent" and not r["followup_at"]
            and r["sent_at"] and datetime.fromisoformat(r["sent_at"]) <= cutoff]

    def on_sent(res):
        if res:
            row, _ = res
            row.update(status="followed_up", followup_at=datetime.now().isoformat(timespec="minutes"))
        store.write_queue(queue, base)

    def make(r):
        subj = r["subject"] if r["subject"].lower().startswith("re:") else f"Re: {r['subject']}"
        return mailer.build(r["email"], subj, r.get("fu_body") or templates.render_key("FOLLOWUP", r),
                            r["message_id"], lang=templates.lang_of(r))

    def on_edit(r, subj, body):
        r["fu_body"] = body  # тема нагадування завжди "Re: <тема першого листа>", щоб лишитись у ланцюжку

    def on_skip(r):
        r["followup_at"] = "skipped"

    reviewer = None
    if todo and not getattr(args, "yes", False):
        print(f"\n🔁 Нагадування: {len(todo)}")
        reviewer = lambda rows: review(rows, args.limit, make, on_edit, on_skip,
                                       lambda: store.write_queue(queue, base))
    n = mailer.send_batch(todo, make, args.live, args.limit, on_sent, reviewer)
    if args.live:
        print(f"✅ Нагадувань надіслано: {n}")
    return n


def cmd_check(args) -> list[str]:
    return mailer.check_replies()


def cmd_bases(args) -> None:
    bases = paths.list_bases()
    if not bases:
        print("Баз ще немає. Знайди компанії: python -m lead_finder.leads --base НАЗВА -q \"...\"")
    for base in bases:
        rows = store.read_queue(base)
        st = Counter(r["status"] for r in rows)
        print(f"{base:30} компаній: {len(store.read_csv(paths.leads_file(base))):5}   листів у черзі: "
              f"{st.get('pending', 0):4}   надіслано: {st.get('sent', 0) + st.get('followed_up', 0):4}   "
              f"відповіли: {st.get('replied', 0)}")


def cmd_daily(args) -> None:
    """check -> followup -> send + список Telegram-контактів на сьогодні + звіт у Telegram."""
    base = paths.resolve_base(args.base)
    args = argparse.Namespace(**{**vars(args), "base": base})
    today = datetime.now()
    queue = store.read_queue(base)
    day = today.strftime("%Y-%m-%d")
    sent_today = store.sent_today(day)
    tg_today_count = sum(1 for r in queue if (r.get("tg_status") or "").endswith(day))
    email_left = max(0, args.limit - sent_today)
    tg_left = max(0, args.tg - tg_today_count)
    if sent_today or tg_today_count:
        print(f"Сьогодні вже було: листів {sent_today}, Telegram {tg_today_count}. "
              f"Залишок на сьогодні: листів {email_left}, Telegram {tg_left}.")

    report = [f"📬 Outreach {today:%d.%m}, база «{base}»"]
    try:
        replied = mailer.check_replies()
        if replied:
            report.append("💬 ВІДПОВІЛИ (відповідай вручну!):\n" + "\n".join(f"• {n}" for n in replied))
    except SystemExit:
        raise
    except Exception as e:
        report.append(f"⚠ check: {e}")

    # 1) Telegram: обираємо до розсилки, щоб одна компанія не отримала і лист, і повідомлення
    queue = store.read_queue(base)
    store.ensure_priority(queue)
    tg_today = store.by_priority([r for r in queue if r.get("telegram") and r["status"] == "pending"
                                  and r["send"].strip().lower() == "yes"])[:tg_left]
    for r in tg_today:
        r.update(status="telegram", tg_status=f"listed {today:%Y-%m-%d}")
    store.write_queue(queue, base)

    # 2) Пошта
    fu = cmd_followup(argparse.Namespace(limit=args.limit, live=True, yes=args.yes, base=base)) or 0
    if email_left and not args.yes:
        print(f"\n✉️  Нові листи: переглянь і схвали до {email_left}")
    sent = (cmd_send(argparse.Namespace(limit=email_left, live=True, yes=args.yes, base=base)) or 0) if email_left else 0
    report.append(f"📨 Нових листів: {sent}, нагадувань: {fu}")

    queue = store.read_queue(base)
    st = Counter(r["status"] for r in queue)
    report.append("📊 " + ", ".join(f"{k}: {v}" for k, v in st.most_common()))
    if tg_today:
        report.append(f"✈️ Напиши сьогодні в Telegram ({len(tg_today)}), тексти нижче окремими повідомленнями")
    tg_notify("\n\n".join(report))
    print("\n\n".join(report))

    for r in tg_today:
        tg_notify(f"👉 {r['short_name']}: {r['telegram']}")
        tg_notify(r["tg_text"])  # окремим повідомленням, щоб було зручно скопіювати
        print(f"\n👉 {r['short_name']}: {r['telegram']}")

# ---------- запуск ----------

USAGE = """Як користуватись:

  1. python -m lead_finder.outreach prepare --base london    скласти листи з бази компаній у чергу
  2. scripts/run.sh 10 5 london                              перевірити відповіді, переглянути й надіслати листи
                                     (те саме: python -m lead_finder.outreach daily --base london --limit 10 --tg 5)

Інші команди (python -m lead_finder.outreach ...):
  bases            список баз
  rerender         оновити тексти після ручних правок у черзі
  check            лише перевірити, хто відповів (усі бази)
  send --live      лише нові листи (з перевіркою кожного)
  followup --live  лише нагадування

--base можна не вказувати, якщо база одна.
"""


def main() -> None:
    utf8_console()
    if len(sys.argv) == 1:
        print(USAGE)
        return
    ap = argparse.ArgumentParser(prog="python -m lead_finder.outreach", description="Персональні листи агенціям")
    sub = ap.add_subparsers(dest="cmd", required=True)
    base_opt = argparse.ArgumentParser(add_help=False)
    base_opt.add_argument("--base", help="назва бази (тека data/bases/<назва>)")
    sub.add_parser("bases", help="список баз")
    sub.add_parser("prepare", parents=[base_opt], help="скласти листи з бази компаній у чергу")
    sub.add_parser("rerender", parents=[base_opt], help="перегенерувати тексти після ручних правок")
    for name in ("send", "followup"):
        p = sub.add_parser(name, parents=[base_opt])
        p.add_argument("--limit", type=int, default=20)
        p.add_argument("--live", action="store_true", help="надіслати насправді (без нього лише показ)")
        p.add_argument("--yes", action="store_true", help="без перевірки кожного листа")
    sub.add_parser("check", help="перевірити відповіді у вхідних")
    d = sub.add_parser("daily", parents=[base_opt], help="все за раз: check + followup + send + Telegram-звіт")
    d.add_argument("--limit", type=int, default=10, help="нових листів на день")
    d.add_argument("--tg", type=int, default=5, help="скільки Telegram-контактів на день")
    d.add_argument("--yes", action="store_true", help="без перевірки кожного листа")
    args = ap.parse_args()

    {"bases": cmd_bases, "prepare": cmd_prepare, "rerender": cmd_rerender, "send": cmd_send,
     "followup": cmd_followup, "check": cmd_check, "daily": cmd_daily}[args.cmd](args)
