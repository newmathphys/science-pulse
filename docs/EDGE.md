# Edge-синхронизация: Cloudflare R2 (картинки) и D1 (состояние)

Документ описывает перенос карточек и узлов знаний на edge: картинки — в R2,
узлы — в D1, через Cloudflare Worker.

Код: `science_pulse/edge.py` (`EdgeSync`).
CLI: `python -m science_pulse.cli edge [--limit N] [--json]`.
Тесты: `tests/test_edge.py`.

## Зачем

Локальный сайт (GitHub Pages) держит картинки в репозитории и состояние в
SQLite. На edge это даёт: CDN картинок без коммитов в Git, «живой» граф знаний
из D1 и стабильные ссылки `og:image` для соцсетей. Edge — это «эшелон 2»:
сайт читает данные из D1, а не из Git.

## Что синхронизируется

Для каждого **опубликованного** поста отправляется:

- карточка `cards/{id}.png` → **R2** (`card_r2_url`);
- узел знаний → **D1** (`knowledge_nodes`): `id`, `domain`, `title`, `hook`,
  `body`, `formula`, `js_fn`, `merkle_hash`, `pagerank`, `poincare_x`,
  `poincare_y`, `source_url`.

`pagerank` и координаты Пуанкаре считаются тем же кодом, что и для сайта
(`science_pulse/graph.py`), поэтому граф на edge и локально совпадает.

## Как работает

`EdgeSync.sync(limit)` шлёт на каждый пост:

```
POST {CF_WORKER_URL}/api/ingest
Authorization: Bearer {INGEST_SECRET}
multipart/form-data: meta=<JSON>, png=<файл>
```

Worker (`cloudflare/worker.js`) кладёт `png` в R2 по ключу `cards/{id}.png`,
а `meta` — в D1 (`INSERT OR REPLACE INTO knowledge_nodes …`). Ответ `200/201/204`
считается успехом.

## D1-Primary и lease-lock

С версии 2026-11-11 CI работает в режиме **D1-Primary**:

- D1 — источник истины для записи;
- локальный `data/science.db` — рабочая копия/кэш, в Git не коммитится;
- каждая мутирующая операция (`harvest`, `publish_next`, `run`, `attach-media`)
  захватывает lease-lock `POST /api/state/lock`;
- второй раннер получает `409` и уходит в `deferred`, не публикуя;
- lock освобождается в `finally` через `POST /api/state/unlock`;
- TTL по умолчанию 900 секунд (`edge.lock_ttl_seconds`);
- до деплоя Worker с `/api/state/lock` включён `edge.lock_required: false`:
  lock работает в режиме `degraded` и не блокирует конвейер. После деплоя
  поставьте `lock_required: true`, чтобы второй раннер уходил в `deferred`.

Перед сменой режима примените схему:

```bash
cd cloudflare
wrangler d1 execute science-pulse --file=schema.sql
```

Проверка:

```bash
python -m science_pulse.cli state --pull
python -m science_pulse.cli state --push
```

`data/science.db` удалён из индекса Git; снимок состояния хранится в
GitHub Release `state-backup` как `state_backup.sqlite.gz`.

## Внешний будильник `science-pulse-cron`

Основной Worker живёт в аккаунте `751f...`; отдельный лёгкий Worker-будильник
развёрнут в аккаунте, доступном Wrangler, и не хранит состояние:

```text
https://science-pulse-cron.newmathphys.workers.dev
```

Он вызывает GitHub `workflow_dispatch` в `06/10/14/18 UTC`, проверяет
тишину >8 ч по D1 и имеет защищённый `POST /run` (Bearer `TRIGGER_SECRET`).
Это обходит пропуски GitHub Actions schedule; двойную публикацию отсекает
`publish_min_interval_hours`.

Код: `cloudflare/cron/cron_worker.js`, конфиг: `cloudflare/cron/wrangler.toml`.

### Авторизация без просроченного PAT

Cron использует **GitHub App installation token**, а не персональный PAT:

1. GitHub → Settings → Developer settings → GitHub Apps → New GitHub App.
2. Permissions: `Actions: read/write`, `Contents: read`, `Metadata: read-only`.
3. Install App на репозитории `newmathphys/science-pulse`; запомнить
   Installation ID из URL `/settings/installations/<id>`.
4. Сгенерировать приватный ключ и привести его к PKCS#8:

```bash
openssl pkcs8 -topk8 -nocrypt -in app.private-key.pem -out app.pkcs8.pem
```

5. Записать секреты Worker:

```bash
cd cloudflare/cron
npx wrangler secret put GH_APP_ID
npx wrangler secret put GH_APP_INSTALLATION_ID
cat app.pkcs8.pem | npx wrangler secret put GH_APP_PRIVATE_KEY
npx wrangler secret put TG_BOT_TOKEN
npx wrangler secret put TG_ADMIN_CHAT_ID
npx wrangler secret delete GH_PAT
npx wrangler deploy
```

Installation token живёт 1 час и создаётся заново на каждом dispatch;
персонального токена, который может просрочиться, больше нет.

### Пульс и мониторинг

`GET https://science-pulse-cron.newmathphys.workers.dev/health` возвращает:

- `auth`: `github_app`, `pat_fallback` или `none`;
- `last_dispatch_at`, `last_dispatch_ok`, `last_status`, `last_error`;
- `alert_configured`.

Каждый dispatch пишет пульс в D1 KV (`cron_last_*`). При ошибке Worker
отправляет алерт в Telegram, если заданы `TG_BOT_TOKEN`/`TG_ADMIN_CHAT_ID`.
GitHub Actions fallback (`schedule: 0 6,10,14,18 * * *`) включается только
при отказе основного диспетчера.

## Cron и watchdog

`wrangler.toml` содержит `[triggers] crons = ["0 * * * *"]`. Worker:

- в UTC-часы `05/08/11/14/18` (= 08/11/14/17/21 МСК) вызывает GitHub
  `workflow_dispatch` с `command=run` — **это единственный источник публикаций**;
- вне слотов публикации нет: при тишине >8 ч сторож вызывает `doctor`
  (диагностика + пересборка сайта + метрики), а НЕ `run`. Раньше он будил `run`
  и давал посты вне расписания (03:00 и 23:00 UTC);
- не алертит при `kv.paused=1`;
- принимает Telegram-команды `/run`, `/status`, `/pause`, `/resume`
  (при заданном `TG_WEBHOOK_SECRET` проверяет
  `X-Telegram-Bot-Api-Secret-Token`).

GitHub `schedule` **удалён** из workflow: его таймер задерживался до суток и
сдвигал слоты (вместо 08:00 прогон приходил в 06:00). Остались `push` и
`workflow_dispatch`. Двойную публикацию всё равно отсекает
`publish_min_interval_hours` (по умолчанию 2 часа): второй запуск получает
`deferred(slot)`.

## Включение

1. Разверните Worker и хранилища (см. `docs/TOKENS.md`):

```bash
cd cloudflare
wrangler d1 create science-pulse
wrangler d1 execute science-pulse --file=schema.sql
wrangler r2 bucket create science-pulse-cards
wrangler secret put INGEST_SECRET
wrangler deploy
```

2. Задайте в `.env` / GitHub Secrets:

```env
CF_WORKER_URL=https://science-pulse-edge.<account>.workers.dev
INGEST_SECRET=<тот же секрет, что в Worker>
```

3. Отправьте опубликованные посты:

```bash
python -m science_pulse.cli edge --limit 50
python -m science_pulse.cli edge --json
```

## Нюансы

- **Идемпотентность:** Worker делает `INSERT OR REPLACE` — повторная отправка
  не создаёт дублей; картинка перезаписывается тем же ключом.
- **Нет карточки — не отправляем:** пост без файла карточки пропускается с
  пометкой `нет карточки` (не ошибка синхронизации данных).
- **Без секретов команда честно отказывается** (`CF_WORKER_URL/INGEST_SECRET
  не заданы`, код возврата 1).
- **Токен бота не участвует:** картинка уходит бинарём из нашего процесса, а не
  через Telegram CDN.
- **Ошибка одной площадки не мешает другим:** результат по каждому посту
  возвращается отдельно (`results[]`).

## Проверка

```bash
python -m unittest tests.test_edge -v
python -m science_pulse.cli edge --json   # при заданных CF_WORKER_URL/INGEST_SECRET
```

## D1 write budget

Free D1 даёт **100 000 rows_written в сутки**. Полный `push_state` всех таблиц
(особенно append-only `metrics`) быстро съедает лимит.

- `StateSync.push` по умолчанию **не отправляет `metrics`** — это история,
  она остаётся локально; включается только явно:
  `edge.push_metrics: true`.
- `posts/publications/sources/kv/seen` — обязательный минимум для D1-Primary.
- При 100k лимите D1 пишет ошибки до 00:00 UTC; не делать ручных full-push.
- Следить: `cron_last_*` в KV и `/doctor` → «Пульс cron».
