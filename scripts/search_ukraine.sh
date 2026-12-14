#!/usr/bin/env bash
# Пошук агенцій по всій Україні (Google Places API): python -m lead_finder.leads для кожного міста.
#
#   scripts/search_ukraine.sh            — запуск
#   DRY_RUN=1 scripts/search_ukraine.sh  — тільки показати, що буде зроблено, і скільки це запитів
#
# Якщо скрипт перервався, просто запусти його знову: міста, які вже оброблено, він пропустить
# (вони записані в data/.done_cities_<база>). Щоб почати з нуля, видали цей файл.

set -euo pipefail
cd "$(dirname "$0")/.."   # корінь проєкту

BASE="${BASE:-ukraine}"     # у яку базу зберігати (data/bases/<BASE>)
DONE_FILE="data/.done_cities_$BASE"   # оброблені міста цієї бази
mkdir -p data/logs
LOG_FILE="data/logs/search_$(date +%Y%m%d_%H%M).log"
PYTHON="${PYTHON:-python}"
PAUSE="${PAUSE:-3}"          # пауза між містами, секунд
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8   # Windows: щоб кирилиця й емодзі не ламали вивід

# Що шукаємо (до кожного додається назва міста)
QUERIES=(
  "маркетингова агенція"
  "digital агенція"
  "рекламна агенція"
  "SMM агенція"
  "агенція контекстної реклами"
)

# Великі міста: до 60 результатів на запит (3 сторінки = до 3 запитів до API)
BIG_CITIES=(Київ Львів Харків Одеса Дніпро)
BIG_MAX=60

# Інші обласні центри та великі міста: до 20 результатів (1 запит до API)
CITIES=(
  Запоріжжя Вінниця "Івано-Франківськ" Тернопіль Луцьк Рівне Хмельницький
  Житомир Чернівці Ужгород Полтава Черкаси Чернігів Суми Миколаїв
  Кропивницький Херсон "Біла Церква" Кременчук "Кривий Ріг"
)
SMALL_MAX=20

# ---------- перевірки ----------

if [[ ! -d lead_finder/leads ]]; then
  echo "❌ Не знайшов пакет lead_finder у корені проєкту" >&2; exit 1
fi
if [[ -z "${DRY_RUN:-}" ]] && ! grep -qE '^GOOGLE_PLACES_KEY=.+' .env 2>/dev/null && [[ -z "${GOOGLE_PLACES_KEY:-}" ]]; then
  echo "❌ GOOGLE_PLACES_KEY не задано в .env" >&2; exit 1
fi
touch "$DONE_FILE"

# ---------- оцінка кількості запитів ----------

per_big=$(( (BIG_MAX + 19) / 20 ))
per_small=$(( (SMALL_MAX + 19) / 20 ))
max_requests=$(( ${#QUERIES[@]} * (${#BIG_CITIES[@]} * per_big + ${#CITIES[@]} * per_small) ))
echo "📍 Міст: $(( ${#BIG_CITIES[@]} + ${#CITIES[@]} )), запитів на місто: ${#QUERIES[@]}"
echo "💰 Максимум запитів до Google Places: ${max_requests} (безкоштовно ~1000 на місяць + кредити trial)"
echo

# ---------- обробка одного міста ----------

run_city() {
  local city="$1" max="$2"
  if grep -qxF "$city" "$DONE_FILE"; then
    echo "⏭  $city — вже оброблено, пропускаю"
    return
  fi

  local args=()
  for q in "${QUERIES[@]}"; do
    args+=(-q "$q $city")
  done

  echo "=== $city (до $max на запит) ==="
  if [[ -n "${DRY_RUN:-}" ]]; then
    for q in "${QUERIES[@]}"; do echo "   🔎 $q $city"; done
    return
  fi

  if "$PYTHON" -m lead_finder.leads "${args[@]}" --max "$max" --base "$BASE" 2>&1 | tee -a "$LOG_FILE"; then
    echo "$city" >> "$DONE_FILE"
  else
    echo "⚠  $city — помилка, місто буде повторено при наступному запуску" | tee -a "$LOG_FILE"
  fi
  sleep "$PAUSE"
}

for city in "${BIG_CITIES[@]}"; do run_city "$city" "$BIG_MAX"; done
for city in "${CITIES[@]}";     do run_city "$city" "$SMALL_MAX"; done

# ---------- підсумок ----------

OUT="data/bases/$BASE/leads.csv"
if [[ -z "${DRY_RUN:-}" && -f "$OUT" ]]; then
  echo
  "$PYTHON" - "$OUT" <<'PY'
import csv, sys
from collections import Counter
rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8-sig", newline="")))
st = Counter(r["status"] for r in rows)
print(f"✅ Всього у {sys.argv[1]}: {len(rows)} компаній")
print(f"   з email: {sum(1 for r in rows if r['emails'])}")
print(f"   з Telegram: {sum(1 for r in rows if r['telegram'])}")
print(f"   статуси: " + ", ".join(f"{k}: {v}" for k, v in st.most_common()))
PY
  echo "📝 Лог: $LOG_FILE"
fi
