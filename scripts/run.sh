#!/usr/bin/env bash
# Outreach за один запуск: перевірка відповідей -> нагадування -> нові листи -> Telegram-звіт
#
#   scripts/run.sh                 — 10 листів і 5 Telegram-контактів (якщо база одна)
#   scripts/run.sh 15 3 london     — 15 листів і 3 Telegram-контакти з бази london
#
# Денний ліміт спільний для всіх баз: скринька одна.
#
# Якщо запустити двічі за день, другий запуск не перевищить денний ліміт.

set -euo pipefail
cd "$(dirname "$0")/.."   # корінь проєкту

LIMIT="${1:-10}"
TG="${2:-5}"
BASE="${3:-}"
PYTHON="${PYTHON:-python}"

export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1   # UTF-8 на Windows + підказки видно одразу в Git Bash

# Віртуальне середовище, якщо є (Windows Git Bash або Linux/macOS)
for venv in .venv venv; do
  if [[ -f $venv/Scripts/activate ]]; then source $venv/Scripts/activate; break; fi
  if [[ -f $venv/bin/activate ]]; then source $venv/bin/activate; break; fi
done

"$PYTHON" -m lead_finder.outreach daily --limit "$LIMIT" --tg "$TG" ${BASE:+--base "$BASE"}
