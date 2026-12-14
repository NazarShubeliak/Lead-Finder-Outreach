# Lead Finder

Знаходить компанії та збирає з їхніх сайтів email, телефони, Telegram, Instagram, Facebook і LinkedIn у `data/leads.csv` (відкривається в Google Sheets / Excel).

## Встановлення

```bash
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
python -m lead_finder                             # графічний інтерфейс
```

Усі робочі файли (база, черга, свої шаблони) лежать у теці `data/` і не потрапляють у Git.

## Режим 1: свій список сайтів (безкоштовно)

Збери сайти, наприклад, із рейтингів digital-агенцій, і встав у `data/sites.txt` по одному на рядок:

```bash
python -m lead_finder.leads --urls data/sites.txt
```

## Режим 2: пошук через Google Places API

1. console.cloud.google.com → створи проєкт → увімкни **Places API (New)** → створи API key → `GOOGLE_PLACES_KEY` у `.env`.
2. Перед запуском перевір ціни та безкоштовний ліміт на сторінці Google Maps Platform Pricing. Поля сайт/телефон/рейтинг тарифікуються за вищим тарифом. Постав ліміт (quota) у консолі, щоб не отримати несподіваний рахунок.

```bash
python -m lead_finder.leads -q "маркетингова агенція Львів" -q "digital агенція Київ" --max 60
```

## Пошук по всій Україні

```bash
chmod +x scripts/*.sh
DRY_RUN=1 scripts/search_ukraine.sh   # подивитись план і кількість запитів
scripts/search_ukraine.sh             # запуск
```

25 міст × 5 типів агенцій, максимум 175 запитів до API. Якщо скрипт перерветься, запусти його ще раз: оброблені міста він пропустить. Міста та запити налаштовуються масивами на початку скрипта.

## Що в результаті

| Колонка | Що це |
|---|---|
| emails, phones, telegram, instagram, facebook, linkedin | Знайдені контакти |
| rating, reviews, address | З Google (тільки режим 2) |
| status | `ok`, `no contacts`, `site unreachable` або `no website` |
| notes | Порожня, для твоїх нотаток: коли писав і що відповіли |

Повторний запуск дописує тільки нові компанії, дублікати за доменом пропускаються. Тож можна запускати з новими запитами в той самий файл.

## Листи агенціям (python -m lead_finder.outreach)

```bash
python -m lead_finder.outreach prepare               # складає персональні листи -> data/outreach_queue.csv
python -m lead_finder.outreach rerender              # після ручних правок short_name / services
python -m lead_finder.outreach send --limit 20       # тестовий показ, нічого не надсилає
python -m lead_finder.outreach send --limit 20 --live
python -m lead_finder.outreach check                 # хто відповів (Gmail IMAP)
python -m lead_finder.outreach followup --live       # одне нагадування через 4+ дні
```

1. **Gmail:** увімкни двоетапну перевірку, створи «Пароль застосунку» і встав його в `EMAIL_PASS`.
2. **prepare:** відкрий `data/outreach_queue.csv` і перевір `short_name`. Щоб пропустити компанію, постав `send` = `no`. Тексти листів редагуються в розділі «Шаблони» програми (зберігаються в `data/templates.json`; стандартні лежать у `lead_finder/outreach/templates.py`).
3. **Щодня:** `check` → `followup --live` → `send --live`. Колонку `tg_text` копіюй і надсилай вручну за посиланням з `telegram`.

### Запуск одною командою

`scripts/run.sh` (або `scripts/run.sh 15 3`, щоб змінити кількість листів і Telegram-контактів) запускає `python -m lead_finder.outreach daily`:
1. перевіряє відповіді;
2. обирає 5 компаній для Telegram (їм лист не надсилається);
3. надсилає нагадування і 10 нових листів, спершу компаніям з вищим `priority`;
4. надсилає тобі в Telegram звіт, хто відповів, і 5 контактів із готовими текстами.

Перед надсиланням скрипт показує кожен лист і питає:
`y` надіслати, `e` відкрити в редакторі (Windows: Блокнот) і виправити, `s` пропустити назавжди, `l` пізніше, `q` стоп.
Пропущені компанії замінюються наступними, доки не набереться ліміт. Надсилання починається після перевірки.
Щоб надіслати без перевірки: `python -m lead_finder.outreach daily --yes`.

Якщо запустиш двічі за день, другий запуск не надішле більше за денний ліміт.

Статуси: `pending` → `sent` → `followed_up`, або `replied` / `bounced` / `telegram` (написати вручну).

## Важливо

- **Не більше 20–30 листів на день** з одного Gmail, особливо в перші тижні. Нова скринька, з якої раптом пішли сотні листів, швидко потрапляє в спам або блокується.
- Хто відповів, тому далі пиши вручну. Хто попросив не писати, того видали з черги.

- Пиши персонально, по 10–15 повідомлень на день, а не масовою розсилкою.
- Якщо людина просить більше не писати, видали її з таблиці.
- Google Maps не парсимо напряму, бо це заборонено правилами Google. Для цього є офіційний API.
