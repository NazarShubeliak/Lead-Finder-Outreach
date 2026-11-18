"""
Outreach: персональні листи агенціям з leads.csv.

  python outreach.py prepare            # скласти листи -> outreach_queue.csv (переглянь і поправ!)
  python outreach.py send --limit 20    # надіслати наступні N листів (за замовчуванням тестовий режим)
  python outreach.py check              # перевірити вхідні: хто відповів
  python outreach.py followup           # одне нагадування тим, хто мовчить 4+ днів

Щодня:  check -> followup -> send
Налаштування: .env (SMTP_*, IMAP_*, SENDER_*), див. .env.example
"""

import argparse
import asyncio
import csv
import email.utils
import imaplib
import json
import os
import random
import re
import smtplib
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

LEADS = Path(os.getenv("LEADS_FILE", "leads.csv"))
QUEUE = Path(os.getenv("QUEUE_FILE", "outreach_queue.csv"))

SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_SSL = os.getenv("SMTP_SSL", "1") == "1"
IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com")
EMAIL_USER = os.getenv("EMAIL_USER", "")
EMAIL_PASS = os.getenv("EMAIL_PASS", "")         # для Gmail: пароль застосунку, не звичайний пароль

SENDER_NAME = os.getenv("SENDER_NAME", "Назар Шубеляк")
SENDER_TG = os.getenv("SENDER_TG", "@nazarshb")
PORTFOLIO = os.getenv("PORTFOLIO", "https://nazarshubeliak.github.io/uk/")

DELAY_MIN, DELAY_MAX = int(os.getenv("DELAY_MIN") or 60), int(os.getenv("DELAY_MAX") or 180)                   # пауза між листами, секунд
FOLLOWUP_DAYS = 4

FIELDS = ["send", "priority", "name", "short_name", "city", "services", "email", "telegram",
          "website", "rating", "reviews", "subject", "body", "tg_text", "status", "sent_at",
          "message_id", "followup_at", "fu_body", "replied_at", "tg_status", "notes"]

FREE_MAIL = ("gmail.com", "ukr.net", "i.ua", "outlook.com", "yahoo.com", "meta.ua", "hotmail.com")
TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "")      # той самий бот, що в моніторі замовлень
TG_CHAT_ID = os.getenv("TG_CHAT_ID", "")

# ---------- Шаблони (правь під себе) ----------

SUBJECT = "Автоматичні звіти з реклами для {short_name}"

BODY = """Добрий день!

Мене звати {sender}, я Python-розробник і автоматизую рутину маркетингових агенцій.

Бачу, що в {short_name} ви {services_phrase}. Скільки часу у вас іде на щотижневі звіти?

Я роблю так, щоб дані з Google Ads, Meta, TikTok та інших платформ самі збирались у Google Sheets або в готовий звіт для клієнта за розкладом, без ручного копіювання. Схоже рішення вже працює в компанії, де я працюю: тижневі та місячні звіти з 6+ рекламних платформ.

Якщо цікаво, можу за 15 хвилин показати, як це виглядає.

Портфоліо: {portfolio}

--
{sender}
Telegram: {tg}

Якщо тема не актуальна, просто відпишіть, і я більше не писатиму."""

FOLLOWUP = """Добрий день!

Підкажіть, будь ласка, чи актуальна для вас тема автоматизації звітів? Якщо ні, нічого страшного, більше не турбуватиму.

--
{sender}
Telegram: {tg}"""

TG_TEXT = """Добрий день! Мене звати {sender}, я Python-розробник і автоматизую рутину маркетингових агенцій.

Бачу, що в {short_name} ви {services_phrase}. Скільки часу у вас іде на щотижневі звіти?

Роблю так, щоб дані з Google Ads, Meta, TikTok та ін. самі збирались у Google Sheets або готовий звіт за розкладом. Схоже рішення вже працює: звіти з 6+ платформ.

Якщо цікаво, покажу за 15 хвилин. Портфоліо: {portfolio}"""

SERVICES = {
    "таргетовану рекламу": ["таргет", "target", "meta ads", "facebook ads", "instagram ads"],
    "контекстну рекламу": ["контекст", "google ads", "ppc", "пошукова реклама"],
    "SMM": ["smm", "соцмереж", "соц. мереж"],
    "SEO": ["seo", "просування сайт"],
    "TikTok-рекламу": ["tiktok ads", "реклама в tiktok", "реклама tiktok"],
}

# ---------- Шаблони з templates.json ----------
# Тексти вище — стандартні. Свої версії (з розділу «Шаблони» в app.py) лежать у templates.json
# і завантажуються поверх стандартних. Порожнє поле в файлі = стандартний текст.

TEMPLATES_FILE = Path(os.getenv("TEMPLATES_FILE", "templates.json"))
TEMPLATE_KEYS = ("SUBJECT", "BODY", "FOLLOWUP", "TG_TEXT")
DEFAULT_TEMPLATES = {k: globals()[k] for k in TEMPLATE_KEYS}
TEMPLATE_VARS = {
    "short_name": "назва компанії (коротка)",
    "city": "місто",
    "services_phrase": "що вони роблять, напр. «ведете SMM та SEO для клієнтів»",
    "sender": "твоє ім'я",
    "tg": "твій Telegram",
    "portfolio": "посилання на портфоліо",
}


def load_templates() -> None:
    data = {}
    if TEMPLATES_FILE.exists():
        try:
            data = json.loads(TEMPLATES_FILE.read_text(encoding="utf-8"))
        except (ValueError, OSError) as e:
            print(f"⚠ Не вдалося прочитати {TEMPLATES_FILE}, беру стандартні шаблони: {e}", file=sys.stderr)
    for k in TEMPLATE_KEYS:
        v = data.get(k) if isinstance(data, dict) else None
        globals()[k] = v if isinstance(v, str) and v.strip() else DEFAULT_TEMPLATES[k]


def save_templates(values: dict) -> None:
    """Зберігає лише ті шаблони, що відрізняються від стандартних."""
    data = {k: values[k] for k in TEMPLATE_KEYS if values.get(k, "").strip() and values[k] != DEFAULT_TEMPLATES[k]}
    tmp = TEMPLATES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(TEMPLATES_FILE)
    load_templates()


def check_template(tpl: str) -> str:
    """Повертає опис помилки в шаблоні або порожній рядок."""
    try:
        tpl.format(**{k: "" for k in TEMPLATE_VARS})
    except KeyError as e:
        return f"Невідома змінна {{{e.args[0]}}}. Доступні: " + ", ".join(f"{{{k}}}" for k in TEMPLATE_VARS)
    except (ValueError, IndexError):
        return "Зайва або незакрита фігурна дужка. Щоб написати саму дужку, подвій її: {{ або }}"
    return ""


load_templates()

# ---------- Утиліти ----------

def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def ensure_priority(rows: list[dict]) -> None:
    for r in rows:
        if not r.get("priority"):
            r["priority"] = str(priority(r))


def write_queue(rows: list[dict]) -> None:
    tmp = QUEUE.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(QUEUE)  # атомарно: якщо скрипт впаде, черга не зіпсується


def short_name(name: str, website: str) -> str:
    """'Просування сайтів Львів — COMPAS Agency' -> 'COMPAS Agency'"""
    parts = [p.strip(" «»\"'") for p in re.split(r"\s+[—–|:-]\s+|\s*\|\s*", name or "") if p.strip()]
    generic = re.compile(r"просування|розробка|створення|маркетинг\b|агентство інтернет|сайт", re.I)
    good = [p for p in parts if not generic.search(p)] or parts
    latin = [p for p in good if re.search(r"[A-Za-z]{3,}", p)]
    best = (latin or good or [""])[0]
    best = re.sub(r"^(маркетингов\w+|рекламн\w+|digital|діджитал)?\s*(агенці\w+|агентств\w+|компані\w+)\s+",
                  "", best, flags=re.I).strip(" «»\"'")
    if not best or len(best) > 40:
        best = urlparse(website).netloc.removeprefix("www.").split(".")[0].capitalize()
    return best


def city_of(address: str) -> str:
    parts = [p.strip() for p in (address or "").split(",")]
    for p in parts:
        if p and not re.search(r"\d|вулиця|вул\.|проспект|площа|область|Україна|офіс", p, re.I):
            return p
    return ""


def pick_email(emails: str) -> str:
    lst = [e.strip() for e in (emails or "").split(",") if e.strip()]
    for prefix in ("hello@", "info@", "office@", "contact@", "project@", "sales@"):
        for e in lst:
            if e.startswith(prefix):
                return e
    return lst[0] if lst else ""


def services_phrase(found: list[str]) -> str:
    if not found:
        return "працюєте з рекламою для клієнтів"
    if len(found) == 1:
        return f"ведете {found[0]} для клієнтів"
    return f"ведете {', '.join(found[:-1])} та {found[-1]} для клієнтів"


async def detect_services(http: httpx.AsyncClient, sem: asyncio.Semaphore, url: str) -> list[str]:
    if not url:
        return []
    async with sem:
        try:
            r = await http.get(url)
            text = BeautifulSoup(r.text, "html.parser").get_text(" ").lower()
        except Exception:
            return []
    return [name for name, kws in SERVICES.items() if any(k in text for k in kws)]


def priority(row: dict) -> int:
    """Чим вище, тим раніше пишемо. Від 0 до ~10."""
    score = 0
    em = row.get("email", "")
    site_domain = urlparse(row.get("website", "")).netloc.removeprefix("www.")
    if em:
        dom = em.split("@")[-1]
        score += 3 if (dom not in FREE_MAIL and site_domain and dom in site_domain) else 2
    if row.get("telegram"):
        score += 2
    if row.get("services"):
        score += 2  # бачимо, що вони ведуть рекламу, отже звіти їм точно актуальні
    try:
        if float(row.get("rating") or 0) >= 4.5 and int(float(row.get("reviews") or 0)) >= 10:
            score += 2  # жива агенція з клієнтами
        elif int(float(row.get("reviews") or 0)) >= 3:
            score += 1
    except ValueError:
        pass
    return score


def by_priority(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: int(r.get("priority") or 0), reverse=True)


def render(tpl: str, row: dict) -> str:
    return tpl.format(
        sender=SENDER_NAME, tg=SENDER_TG, portfolio=PORTFOLIO,
        short_name=row["short_name"], city=row["city"],
        services_phrase=services_phrase([s for s in row["services"].split(", ") if s]),
    )

# ---------- prepare ----------

async def cmd_prepare(args) -> None:
    leads = read_csv(LEADS)
    queue = read_csv(QUEUE)
    known = {r["email"].lower() for r in queue if r.get("email")} | \
            {r["name"].lower() for r in queue}

    new = []
    for l in leads:
        em = pick_email(l.get("emails", ""))
        tgs = [t.strip() for t in (l.get("telegram") or "").split(",") if t.strip()]
        tgs = [t for t in tgs if not t.rstrip("/").lower().endswith("bot")]  # боти не відповідають
        tg = tgs[0] if tgs else ""
        if l.get("status") != "ok" or not (em or tg):
            continue
        if em.lower() in known or l["name"].lower() in known:
            continue
        known |= {em.lower(), l["name"].lower()}
        new.append({"name": l["name"], "website": l.get("website", ""), "email": em,
                    "telegram": tg, "address": l.get("address", ""),
                    "rating": l.get("rating", ""), "reviews": l.get("reviews", "")})

    print(f"Нових компаній для черги: {len(new)}")
    print("   Визначаю послуги на сайтах (може зайняти кілька хвилин)...")
    sem = asyncio.Semaphore(8)
    async with httpx.AsyncClient(timeout=20, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0"}) as http:
        services = await asyncio.gather(*(detect_services(http, sem, n["website"]) for n in new))

    for n, svc in zip(new, services):
        row = {k: "" for k in FIELDS}
        row.update(send="yes", name=n["name"], short_name=short_name(n["name"], n["website"]),
                   city=city_of(n["address"]), services=", ".join(svc),
                   email=n["email"], telegram=n["telegram"], status="pending",
                   website=n["website"], rating=n["rating"], reviews=n["reviews"])
        row["priority"] = str(priority(row))
        row["subject"] = render(SUBJECT, row)
        row["body"] = render(BODY, row)
        row["tg_text"] = render(TG_TEXT, row)
        queue.append(row)

    write_queue(queue)
    print(f"✅ Черга: {QUEUE} ({len(queue)} всього).")
    print("   Відкрий її, перевір short_name і текст. Щоб пропустити компанію, у колонці send напиши no.")
    print("   Якщо виправив short_name чи services, запусти:  python outreach.py rerender")


def cmd_rerender(args) -> None:
    """Перегенерувати subject/body/tg_text після ручних правок short_name / services."""
    queue = read_csv(QUEUE)
    n = 0
    for row in queue:
        if row["status"] == "pending":
            row["subject"], row["body"], row["tg_text"] = (render(SUBJECT, row), render(BODY, row),
                                                           render(TG_TEXT, row))
            n += 1
    write_queue(queue)
    print(f"✅ Оновлено тексти для {n} листів")

# ---------- send / followup ----------

def smtp_connect():
    if not (EMAIL_USER and EMAIL_PASS):
        sys.exit("❌ EMAIL_USER / EMAIL_PASS не задано в .env")
    s = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT) if SMTP_SSL else smtplib.SMTP(SMTP_HOST, SMTP_PORT)
    if not SMTP_SSL and SMTP_PORT == 587:
        s.starttls()
    if EMAIL_PASS != "-":
        s.login(EMAIL_USER, EMAIL_PASS)
    return s


def build(to: str, subject: str, body: str, reply_to_id: str = "") -> EmailMessage:
    m = EmailMessage()
    m["From"] = email.utils.formataddr((SENDER_NAME, EMAIL_USER))
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = email.utils.formatdate(localtime=True)
    m["Message-ID"] = email.utils.make_msgid(domain=EMAIL_USER.split("@")[-1] or "localhost")
    if reply_to_id:
        m["In-Reply-To"] = reply_to_id
        m["References"] = reply_to_id
    m.set_content(body)
    return m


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


def send_batch(rows: list[dict], make, live: bool, limit: int, on_sent,
               reviewer=None) -> int:
    rows = reviewer(rows) if (live and reviewer) else rows[:limit]
    if not rows:
        print("Нема що надсилати.")
        return 0
    if not live:
        for row in rows:
            msg = make(row)
            print(f"--- ТЕСТ (не надіслано) → {row['email']}\nSubject: {msg['Subject']}\n\n{msg.get_content()}\n")
        print(f"Це був тестовий режим ({len(rows)} листів). Щоб надіслати насправді, додай --live")
        return 0

    smtp = smtp_connect()
    sent = 0
    try:
        for i, row in enumerate(rows):
            msg = make(row)
            try:
                smtp.send_message(msg)
            except smtplib.SMTPServerDisconnected:
                smtp = smtp_connect()
                smtp.send_message(msg)
            except smtplib.SMTPRecipientsRefused:
                row["status"] = "bounced"
                on_sent(None)
                continue
            on_sent((row, msg))
            sent += 1
            print(f"📨 {sent}/{len(rows)} → {row['short_name']} <{row['email']}>")
            if i < len(rows) - 1:
                time.sleep(random.randint(DELAY_MIN, DELAY_MAX))
    finally:
        try:
            smtp.quit()
        except Exception:
            pass
    return sent


def cmd_send(args) -> None:
    queue = read_csv(QUEUE)
    ensure_priority(queue)
    todo = by_priority([r for r in queue if r["status"] == "pending"
                        and r["send"].strip().lower() == "yes" and r["email"]])

    def on_sent(res):
        if res:
            row, msg = res
            row.update(status="sent", sent_at=datetime.now().isoformat(timespec="minutes"),
                       message_id=msg["Message-ID"])
        write_queue(queue)  # зберігаємо після кожного листа

    make = lambda r: build(r["email"], r["subject"], r["body"])

    def on_edit(r, subj, body):
        r["subject"], r["body"] = subj, body

    def on_skip(r):
        r["send"] = "no"

    reviewer = None
    if not getattr(args, "yes", False):
        reviewer = lambda rows: review(rows, args.limit, make, on_edit, on_skip, lambda: write_queue(queue))
    n = send_batch(todo, make, args.live, args.limit, on_sent, reviewer)
    if args.live:
        print(f"✅ Надіслано {n}. У черзі ще {len(todo) - n}.")
    return n


def cmd_followup(args) -> None:
    queue = read_csv(QUEUE)
    cutoff = datetime.now() - timedelta(days=FOLLOWUP_DAYS)
    todo = [r for r in queue if r["status"] == "sent" and not r["followup_at"]
            and r["sent_at"] and datetime.fromisoformat(r["sent_at"]) <= cutoff]

    def on_sent(res):
        if res:
            row, _ = res
            row.update(status="followed_up", followup_at=datetime.now().isoformat(timespec="minutes"))
        write_queue(queue)

    def make(r):
        subj = r["subject"] if r["subject"].lower().startswith("re:") else f"Re: {r['subject']}"
        return build(r["email"], subj, r.get("fu_body") or render(FOLLOWUP, r), r["message_id"])

    def on_edit(r, subj, body):
        r["fu_body"] = body  # тема нагадування завжди "Re: <тема першого листа>", щоб лишитись у ланцюжку

    def on_skip(r):
        r["followup_at"] = "skipped"

    reviewer = None
    if todo and not getattr(args, "yes", False):
        print(f"\n🔁 Нагадування: {len(todo)}")
        reviewer = lambda rows: review(rows, args.limit, make, on_edit, on_skip, lambda: write_queue(queue))
    n = send_batch(todo, make, args.live, args.limit, on_sent, reviewer)
    if args.live:
        print(f"✅ Нагадувань надіслано: {n}")
    return n

# ---------- check (IMAP) ----------

def cmd_check(args) -> None:
    if not (EMAIL_USER and EMAIL_PASS):
        sys.exit("❌ EMAIL_USER / EMAIL_PASS не задано в .env")
    queue = read_csv(QUEUE)
    waiting = [r for r in queue if r["status"] in ("sent", "followed_up")]
    if not waiting:
        print("Нема листів, що чекають відповіді.")
        return []

    imap = imaplib.IMAP4_SSL(IMAP_HOST)
    imap.login(EMAIL_USER, EMAIL_PASS)
    imap.select("INBOX", readonly=True)
    replied = 0
    names = []
    for r in waiting:
        domain = r["email"].split("@")[-1].lower()
        # загальні поштові сервіси: шукаємо точну адресу, для доменів компаній - будь-кого з домену
        who = r["email"] if domain in ("gmail.com", "ukr.net", "i.ua", "outlook.com", "yahoo.com") else "@" + domain
        since = datetime.fromisoformat(r["sent_at"]).strftime("%d-%b-%Y")
        typ, data = imap.search(None, "FROM", f'"{who}"', "SINCE", since)
        if typ == "OK" and data and data[0].split():
            r.update(status="replied", replied_at=datetime.now().isoformat(timespec="minutes"))
            replied += 1
            names.append(f"{r['short_name']} <{r['email']}>")
            print(f"💬 Відповідь від {r['short_name']} <{r['email']}>")
    imap.logout()
    write_queue(queue)

    from collections import Counter
    st = Counter(r["status"] for r in queue)
    print(f"✅ Нових відповідей: {replied}. Статуси: " + ", ".join(f"{k}: {v}" for k, v in st.most_common()))
    return names

# ---------- daily ----------

def tg_notify(text: str) -> None:
    if not (TG_BOT_TOKEN and TG_CHAT_ID):
        return
    try:
        httpx.post(f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                   json={"chat_id": TG_CHAT_ID, "text": text[:4000], "disable_web_page_preview": True},
                   timeout=20)
    except Exception as e:
        print(f"⚠ Telegram: {e}")


def cmd_daily(args) -> None:
    """check -> followup -> send + список Telegram-контактів на сьогодні + звіт у Telegram."""
    today = datetime.now()
    queue = read_csv(QUEUE)
    day = today.strftime("%Y-%m-%d")
    sent_today = sum(1 for r in queue if (r.get("sent_at") or "").startswith(day))
    tg_today_count = sum(1 for r in queue if (r.get("tg_status") or "").endswith(day))
    email_left = max(0, args.limit - sent_today)
    tg_left = max(0, args.tg - tg_today_count)
    if sent_today or tg_today_count:
        print(f"Сьогодні вже було: листів {sent_today}, Telegram {tg_today_count}. "
              f"Залишок на сьогодні: листів {email_left}, Telegram {tg_left}.")

    report = [f"📬 Outreach {today:%d.%m}"]
    try:
        replied = cmd_check(args)
        if replied:
            report.append("💬 ВІДПОВІЛИ (відповідай вручну!):\n" + "\n".join(f"• {n}" for n in replied))
    except SystemExit:
        raise
    except Exception as e:
        report.append(f"⚠ check: {e}")

    # 1) Telegram: обираємо до розсилки, щоб одна компанія не отримала і лист, і повідомлення
    queue = read_csv(QUEUE)
    ensure_priority(queue)
    tg_today = by_priority([r for r in queue if r.get("telegram") and r["status"] == "pending"
                            and r["send"].strip().lower() == "yes"])[:tg_left]
    for r in tg_today:
        r.update(status="telegram", tg_status=f"listed {today:%Y-%m-%d}")
    write_queue(queue)

    # 2) Пошта
    fu = cmd_followup(argparse.Namespace(limit=args.limit, live=True, yes=args.yes)) or 0
    if email_left and not args.yes:
        print(f"\n✉️  Нові листи: переглянь і схвали до {email_left}")
    sent = (cmd_send(argparse.Namespace(limit=email_left, live=True, yes=args.yes)) or 0) if email_left else 0
    report.append(f"📨 Нових листів: {sent}, нагадувань: {fu}")

    queue = read_csv(QUEUE)
    from collections import Counter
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


# ---------- CLI ----------

USAGE = """Як користуватись:

  1. python outreach.py prepare     скласти листи з leads.csv у чергу (outreach_queue.csv)
  2. ./run.sh                       перевірити відповіді, переглянути й надіслати листи
                                    (те саме: python outreach.py daily --limit 10 --tg 5)

Інші команди:
  python outreach.py rerender       оновити тексти після ручних правок у черзі
  python outreach.py check          лише перевірити, хто відповів
  python outreach.py send --live    лише нові листи (з перевіркою кожного)
  python outreach.py followup --live  лише нагадування
"""


def main() -> None:
    if len(sys.argv) == 1:
        print(USAGE)
        return
    ap = argparse.ArgumentParser(description="Персональні листи агенціям")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare", help="скласти листи з leads.csv у чергу")
    sub.add_parser("rerender", help="перегенерувати тексти після ручних правок")
    for name in ("send", "followup"):
        p = sub.add_parser(name)
        p.add_argument("--limit", type=int, default=20)
        p.add_argument("--live", action="store_true", help="надіслати насправді (без нього лише показ)")
        p.add_argument("--yes", action="store_true", help="без перевірки кожного листа")
    sub.add_parser("check", help="перевірити відповіді у вхідних")
    d = sub.add_parser("daily", help="все за раз: check + followup + send + Telegram-звіт")
    d.add_argument("--limit", type=int, default=10, help="нових листів на день")
    d.add_argument("--tg", type=int, default=5, help="скільки Telegram-контактів на день")
    d.add_argument("--yes", action="store_true", help="без перевірки кожного листа")
    args = ap.parse_args()

    if args.cmd == "prepare":
        asyncio.run(cmd_prepare(args))
    else:
        {"rerender": cmd_rerender, "send": cmd_send, "followup": cmd_followup, "check": cmd_check,
         "daily": cmd_daily}[args.cmd](args)


if __name__ == "__main__":
    main()
