# Lead Finder & Outreach

A desktop tool that finds B2B leads, enriches them with contacts from their websites, and runs personalised email outreach with human review, follow-ups and reply tracking.

Built to find and contact marketing agencies in Ukraine, Europe and the US: from a Google search to a reviewed, personalised email in the agency's inbox.

![Reviewing a personalised email before sending](docs/screenshots/review.png)

> The UI is in Ukrainian because the tool targets Ukrainian businesses. All screenshots use fictional demo data.

## Features

**Lead search**
- Finds companies through the official **Google Places API (New)** in **any country or city**: name, website, phone, address, city, country, rating. Up to 60 results per query, with pagination.
  - Cyrillic queries get Ukrainian results, others English (`--lang` to override).
- Crawls each company's website in parallel (`asyncio` + `httpx`) and extracts **emails, phones, Telegram, Instagram, Facebook and LinkedIn**.
  - If the homepage has no email, it follows "Contacts" / "About" pages.
  - Decodes Cloudflare-obfuscated emails.
  - Normalises Ukrainian phone numbers to `+380…` and international ones to `+<country code>…`.
  - Keeps the company's own social accounts and drops links to their clients or employees.
- Detects marketplace or social-only "websites" (Prom, Instagram, Linktree…), strips UTM tags, and deduplicates by domain across runs.

**Bases**
- Keep separate **bases** (e.g. `ukraine`, `london`, `leads_from_poland`): each has its own company list and email queue in `data/bases/<name>/`.
- Pick a base in the sidebar and review and send its emails on their own. A search can go into an existing base or create a new one.
- Shared across bases: the daily sending limit (one mailbox), duplicate checks (a company is never emailed twice from different bases), reply tracking.

**Outreach**
- Generates a **personalised email for every company**: a cleaned-up brand name, city, and the services found on its site (PPC, paid social, SMM, SEO).
- **Language by country:** Ukrainian companies get the Ukrainian template, everyone else the English one (with your name in Latin letters and an English portfolio link, if set). The `lang` column in the queue can be changed by hand.
- Puts the best leads first using a **priority score**: corporate email, an active Telegram, rating and number of reviews.
- **Human-in-the-loop review:** every email is shown before sending. You can approve, edit, postpone or skip a company for good.
- Sends over SMTP with randomised pauses and a daily limit, so a mailbox never turns into a spam cannon.
- **Follow-ups go into the same thread** (`In-Reply-To` / `References`) after 4 days of silence.
- **Reply tracking over IMAP**, plus a funnel dashboard.
- **One channel per company:** companies with Telegram get a ready-to-copy message for manual sending instead of an email.

**Interface**
- An **Overview** page with today's to-do list and the funnel, so it's always clear what to do next.
- Review emails one by one: approve, edit, postpone or skip; undo with **← Back**; keyboard shortcuts (Ctrl+Enter approves).
- **Editable templates** for the email, follow-up and Telegram message, in Ukrainian and English: variables like `{short_name}` and `{services_phrase}`, a live preview on a real company from the queue, and validation. Saving offers to update emails already in the queue, leaving hand-edited ones alone.
- A daily sending limit, an "approved" list with a confirmation before sending, and a stop button.
- Light and dark themes.

**Engineering details**
- The GUI never freezes: long tasks run in worker threads and report back to the Tk main loop through a queue.
- The queue file is written atomically (write to `.tmp`, then replace), so a crash in the middle of a send can't corrupt it.
- Each step also has a CLI (`python -m lead_finder.leads`, `python -m lead_finder.outreach`, shell scripts), so everything can be scripted without the GUI.
- Secrets live only in a local `.env`. Lead data never leaves your machine.

## Screenshots

| Lead search | Telegram contacts |
|---|---|
| ![Search](docs/screenshots/search.png) | ![Telegram](docs/screenshots/telegram.png) |
| **Today's plan and funnel** | **Follow-up in the same thread** |
| ![Dashboard](docs/screenshots/dashboard.png) | ![Follow-up](docs/screenshots/followup.png) |
| **Editable templates with live preview** | **Replies** |
| ![Templates](docs/screenshots/templates.png) | ![Replies](docs/screenshots/replies.png) |

## How it works

```
Google Places API ──► leads ──────► leads.csv ──► outreach prepare ──────► queue.csv   (per base)
  (companies)        (crawl sites,   (lead base)   (personalise,           (statuses, edits,
                      extract contacts)             score, render)          message ids)
                                                                                 │
              ┌──────────────────────────────────────────────────────────────────┘
              ▼
   review in GUI ──► SMTP send ──► IMAP reply check ──► follow-up in thread
```

Lead lifecycle in the queue:

```
pending ──► sent ──► followed_up
   │          ├────► replied
   │          └────► bounced
   └──► telegram   (contacted manually)
```

## Tech stack

Python 3.10+, CustomTkinter, asyncio, httpx, BeautifulSoup, Google Places API (New), SMTP / IMAP (smtplib, imaplib), Telegram Bot API, Bash.

## Getting started

```bash
git clone https://github.com/NazarShubeliak/lead-finder.git
cd lead-finder
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m lead_finder
```

Then open **Settings** in the sidebar and fill in:
- **Google Places API key.** Enable *Places API (New)* in Google Cloud Console. New accounts get a free monthly allowance, which is more than enough for thousands of leads.
- **Gmail + App Password.** Turn on 2-Step Verification, then go to *App passwords*. Your normal password won't work here.

Then press **Check mail connection** to make sure Gmail works.

Workflow: **Search → Letters → review → send**. The **Overview** page lists what to do today, in order: check replies, send follow-ups, send new emails, write in Telegram.

## CLI

```bash
python -m lead_finder.leads --base ukraine -q "marketing agency Lviv" --max 60      # search + enrich
python -m lead_finder.leads --base leads_from_poland -q "marketing agency Kraków"  # new base, any country
python -m lead_finder.leads --base ukraine --urls data/sites.txt                   # or crawl your own list of sites
BASE=ukraine scripts/search_ukraine.sh                                             # 25 cities × 5 queries, resumable
python -m lead_finder.outreach bases                                               # list bases
python -m lead_finder.outreach prepare --base leads_from_poland                    # build the personalised queue
scripts/run.sh 10 5 leads_from_poland      # check replies, follow-ups, review & send 10 emails, 5 Telegram contacts
```

## Responsible use

This tool is for low-volume, personal B2B outreach, not bulk spam.
- Every email is reviewed by a human before sending. The default is about 10–20 a day, with random pauses.
- Each email offers an easy opt-out, and skipped companies are never contacted again.
- Companies come from the official Google Places API. Google Maps is not scraped.
- Respect local laws on commercial communication and personal data (e.g. GDPR).

## Project structure

```
lead_finder/
  paths.py              where every file lives (data/, .env); absolute, so any working dir works
  leads/                lead search: python -m lead_finder.leads
    places.py             Google Places API (New) text search
    crawler.py            parallel website crawling, contact pages
    extract.py            emails, phones, socials from HTML
    storage.py            leads.csv: append, dedupe
    cli.py
  outreach/             email outreach: python -m lead_finder.outreach
    config.py             mail / signature / pacing settings from .env
    templates.py          default texts (uk, en), templates.json overrides, rendering
    services.py           services we look for on sites, their names per language
    store.py              queue file: atomic writes, priority score
    prepare.py            build the personalised queue from leads.csv
    mailer.py             SMTP sending, IMAP reply check
    telegram.py           daily report to a Telegram bot
    cli.py                prepare / send / followup / check / daily
  gui/                  desktop app: python -m lead_finder
    app.py                main window, sidebar, background tasks
    state.py              queue helpers and stats for the UI
    widgets.py, theme.py, utils.py
    pages/                one file per sidebar section
data/                   your data, not in git
  bases/<name>/           one folder per base: leads.csv (companies), queue.csv (emails)
  templates.json          your edited templates (shared by all bases)
  sites.txt               your own list of sites
scripts/
  search_ukraine.sh     batch search across cities (resumable)
  run.sh                one-command daily outreach from the terminal
docs/README.uk.md       detailed guide in Ukrainian
```

## License

MIT © Nazar Shubeliak
