"""Пошта: надсилання через SMTP і пошук відповідей через IMAP."""

import email.utils
import imaplib
import random
import smtplib
import sys
import time
from collections import Counter
from datetime import datetime
from email.message import EmailMessage

from lead_finder.outreach import config, store


NO_CREDENTIALS = "❌ EMAIL_USER / EMAIL_PASS не задано в .env"


def smtp_connect():
    if not (config.EMAIL_USER and config.EMAIL_PASS):
        sys.exit(NO_CREDENTIALS)
    if config.SMTP_SSL:
        s = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT)
    else:
        s = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT)
        if config.SMTP_PORT == 587:
            s.starttls()
    if config.EMAIL_PASS != "-":
        s.login(config.EMAIL_USER, config.EMAIL_PASS)
    return s


def build(to: str, subject: str, body: str, reply_to_id: str = "", lang: str = "uk") -> EmailMessage:
    m = EmailMessage()
    m["From"] = email.utils.formataddr((config.sender_name(lang), config.EMAIL_USER))
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = email.utils.formatdate(localtime=True)
    m["Message-ID"] = email.utils.make_msgid(domain=config.EMAIL_USER.split("@")[-1] or "localhost")
    if reply_to_id:
        m["In-Reply-To"] = reply_to_id
        m["References"] = reply_to_id
    m.set_content(body)
    return m


def send_batch(rows: list[dict], make, live: bool, limit: int, on_sent, reviewer=None) -> int:
    """Надсилає листи з паузами. make(row) -> EmailMessage; on_sent((row, msg)) або on_sent(None) при відмові.

    Без live лише показує листи. reviewer(rows) -> схвалені рядки (перевірка кожного листа людиною).
    """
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
                time.sleep(random.randint(config.DELAY_MIN, config.DELAY_MAX))
    finally:
        try:
            smtp.quit()
        except Exception:
            pass
    return sent


def check_replies() -> list[str]:
    """Шукає у вхідних відповіді від компаній, яким писали (з усіх баз). Повертає нові «назва <email>»."""
    if not (config.EMAIL_USER and config.EMAIL_PASS):
        sys.exit(NO_CREDENTIALS)
    queues = store.all_queues()
    if not any(r["status"] in ("sent", "followed_up") for rows in queues.values() for r in rows):
        print("Нема листів, що чекають відповіді.")
        return []

    imap = imaplib.IMAP4_SSL(config.IMAP_HOST)
    imap.login(config.EMAIL_USER, config.EMAIL_PASS)
    imap.select("INBOX", readonly=True)
    names = []
    try:
        for base, queue in queues.items():
            found = 0
            for r in queue:
                if r["status"] not in ("sent", "followed_up"):
                    continue
                domain = r["email"].split("@")[-1].lower()
                # загальні поштові сервіси: шукаємо точну адресу, для доменів компаній - будь-кого з домену
                who = r["email"] if domain in store.FREE_MAIL else "@" + domain
                since = datetime.fromisoformat(r["sent_at"]).strftime("%d-%b-%Y")
                typ, data = imap.search(None, "FROM", f'"{who}"', "SINCE", since)
                if typ == "OK" and data and data[0].split():
                    r.update(status="replied", replied_at=datetime.now().isoformat(timespec="minutes"))
                    names.append(f"{r['short_name']} <{r['email']}>")
                    print(f"💬 Відповідь від {r['short_name']} <{r['email']}> (база «{base}»)")
                    found += 1
            if found:
                store.write_queue(queue, base)
    finally:
        imap.logout()

    st = Counter(r["status"] for rows in queues.values() for r in rows)
    print(f"✅ Нових відповідей: {len(names)}. Статуси: " + ", ".join(f"{k}: {v}" for k, v in st.most_common()))
    return names
