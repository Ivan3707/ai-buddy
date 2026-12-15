# Покрытие тестами и повторный запуск

## Последний локальный замер · 15.12.2026

Рабочая копия Windows amd64 с изменениями поверх `8f96daa`. Docker Engine 29.9.2, Compose 5.6.1. Это результаты аудита до исправлений. Для сравнения с выпуском от 15 ноября требуется повторить замер из чистой ревизии на целевых версиях.

| Проверка | Что удалось подтвердить |
|---|---|
| Go 1.27.3, Goose 3.30.1 | `go vet ./...` прошёл. В двух прогонах прошли 15 пакетов с тестами. У `model` нет тестов. Оба профиля дали **53,0% операторов**, ниже порога 80% |
| Python 3.13.15 | 135 тестов прошли, одно предупреждение, **99,40%**. Статическая проверка контрактов прошла |
| Node 26.13.0, npm 11.20.0 | При первом запуске упал 21 веб-тест из 137 на `localStorage.clear`. С флагом ниже прошли 137/137 веб-тестов и 150/150 тестов расширения и клиента. Осталось предупреждение jsdom о навигации. Нового замера покрытия JS нет |

**Почему две цифры Go.** В ноябре зафиксированы 3742 из 4542 операторов (82,4%). В декабре `go tool cover -func` дважды показал 53,0%. Причина расхождения пока неизвестна. Для вывода о регрессии сравните ревизии, версии Go, списки пакетов, пропуски и число покрытых и всех операторов по каждому профилю.

**Проверка запуска.** В декабре использовали готовые локальные образы с `--no-build --pull never`, изолированную сеть, PostgreSQL в tmpfs, `DEMO_SEED=0`, mock и BM25. Проверили вход трёх ролей, план и формы. Связь образов с ревизией не установлена. Сборку из исходников по [README](../../README.md), браузерные сценарии и установку расширения ещё предстоит проверить.

## Повторить на целевых версиях

В отдельном окне PowerShell из корня чистой копии без секретов проверьте локальный контекст Docker. [Тестовый Compose](../../compose.test.yaml) монтирует каталог на запись, скачивает зависимости и обновляет `coverage/`. Перед повтором сохраните нужные отчёты отдельно. Для каждого прогона создавайте новый проект.

```powershell
git rev-parse HEAD
git status --short
docker context show
docker compose version
$testProject = 'aibuddy-tests-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$testArgs = @('compose','--env-file','.env.example','-p',$testProject,'-f','compose.test.yaml')
docker @testArgs config --quiet
```

После успешной проверки выполните команды по очереди. Запишите код возврата каждого набора, даже если следующий прошёл. В конце `down` остановит временную БД и удалит сеть проекта. Именованные тома кэшей останутся.

```powershell
docker @testArgs run --rm go
"Go exit = $LASTEXITCODE"
docker @testArgs run --rm python
"Python exit = $LASTEXITCODE"
docker @testArgs run --rm node
"Node exit = $LASTEXITCODE"
docker @testArgs down
```

- [Go 1.26](../../scripts/test-go.sh) использует PostgreSQL 16 в tmpfs. Goose 3.24.1 применяет миграции к двум свежим базам, затем идут vet, тесты с `RUN_E2E=1` и подсчёт покрытия. При результате ниже 80% скрипт вернёт ошибку даже после успешных тестов. Сохраните `coverage/go/coverage.out` и `coverage/go/index.html`.
- [Python 3.12](../../scripts/test-python.sh) проверяет `app` через pytest. Отчёты находятся в `coverage/ai/`.
- [Node 22](../../scripts/test-node.sh) выполняет `npm ci` и проверяет web, расширение и клиент последовательно. При ошибке следующие проверки могут не запуститься. Пути отчётов приведены в исторической таблице ниже.

Порог скриптов составляет **80% для каждой части**. Go считает операторы, Python и JS — строки. [CI](../../.github/workflows/ci.yml) отдельно проверяет форматирование, гонки Go, сборку и контракты работающего приложения. Успех отдельных тестов не подтверждает прохождение всех этих проверок.

## Как проводили локальный аудит

**Go.** Из `apps/backend` с `GOPROXY=off`, `RUN_E2E=1` и двумя временными базами по [схеме из инструкции Git Bash](postgres-integration-git-bash.md) после миграций до v7 запускали `go test -p 1 -count=1 -coverpkg=./... -coverprofile=<путь-к-профилю> ./...`, один раз с `-json`. Итог брали из `go tool cover -func=<путь-к-профилю>`. Тест `TestOpenPostgresLive` пропущен. Оставьте `VERIFY_DATABASE_CONNECTION` выключенным, поскольку он использует отдельные настройки `DB_*`.

**Python.** Из `apps/ai` в подготовленном окружении с `LLM_PROVIDER=mock`, `KB_SOURCE=markdown`, `RAG_MODE=bm25`, `HF_HUB_OFFLINE=1` и временным `COVERAGE_FILE` запускали `python -m pytest -q -p no:cacheprovider --cov=app --cov-report=term --cov-fail-under=80 --tb=no`. Из корня с `CHECK_LIVE=0` запускали `python scripts/check_contracts.py`.

**Обход только для Node 26.** В отдельном окне PowerShell из корня с установленными зависимостями выполните команды ниже и закройте окно. Для контрольного прогона используйте Node 22 без флага.

```powershell
$env:NODE_OPTIONS = '--no-experimental-webstorage'
$env:npm_config_offline = 'true'
npm.cmd test
```

## Исторический замер · 15.11.2026

Ветка `release/submission`. Ниже сохранены результаты и методика выпуска. Для нового прогона используйте команды с отдельным именем проекта выше.

| Часть | Команда | Тестов | Покрытие | Ветвления | Отчёт |
|---|---|---|---|---|---|
| Go backend | `docker compose -f compose.test.yaml run --rm go` | 14 пакетов: unit, интеграция с PostgreSQL, E2E HTTP | **82,4%** (statements) | — | `coverage/go/index.html`, `coverage/go/coverage.out` |
| Python AI | `docker compose -f compose.test.yaml run --rm python` | 135 | **99,4%** | — | `coverage/ai/index.html`, `coverage/ai/coverage.xml` (Cobertura) |
| Web (React) | `docker compose -f compose.test.yaml run --rm node` | 137 | **85,3%** | 82,3% | `coverage/web/index.html`, `coverage/web/lcov.info` |
| Chrome-расширение | там же | 144 | **99,8%** | 96,7% | `coverage/extension/lcov.info` |
| API-клиент `packages/client` | там же | 6 | **90,6%** | 100% | `coverage/client.lcov.info` |

Папка `coverage/` в Git не попадает (она в `.gitignore`), отчёты пересоздаются командой выше.

### Методика по частям

**Go.** Команда: `go test -p 1 -count=1 -coverpkg=./... -coverprofile=coverage.out ./...` с `RUN_E2E=1`. Тесты идут на временном `postgres:16-alpine` в tmpfs; приложенческая БД не используется. Межпакетный `-coverpkg` засчитывает оператор, если её выполнил тест любого пакета. Знаменатель — весь код backend, включая служебные команды. Ничего не исключено.

| Пакет | Покрыто / всего statements | % |
|---|---|---|
| `internal/handler` (HTTP API) | 995 / 1159 | 85,8 |
| `internal/service` (бизнес-правила) | 1289 / 1523 | 84,6 |
| `internal/repository` (SQL) | 942 / 1109 | 84,9 |
| `internal/middleware` (JWT, RBAC, метрики) | 61 / 67 | 91,0 |
| `internal/security` (пароли, JWT) | 67 / 80 | 83,8 |
| `internal/app`, `internal/database`, `migrations` | 78 / 93 | 83,9 |
| `cmd/*` (служебные команды: init-catalog, sync-hr, seed-demo, нагрузочные утилиты) | 310 / 511 | 60,7 |
| **Итого** | **3742 / 4542** | **82,4** |

**Python.** Команда: `pytest --cov=app`. Тесты работают в режиме `LLM_PROVIDER=mock` и с поддельным HTTP-транспортом, поэтому в сеть не ходят. Знаменатель — весь пакет `apps/ai/app`. Каталог `eval/` — инструмент оценки качества модели, а не код сервиса, поэтому в знаменатель не входит.

**Web.** Команда: `vitest run --coverage` (v8). Знаменатель — `apps/web/src/**/*.{ts,tsx}` без `main.tsx` (точка монтирования React) и самих тестов. Общий виджет Бади (`apps/extension/buddy/widget.js`) подключается в сайт через alias и меряется в части расширения.

**Расширение.** Команда: `node --test --experimental-test-coverage`. Знаменатель — весь прикладной код: `lib/**`, `buddy/**`, `background.js`. Тесты гоняют виджет в jsdom так же, как это делает пользователь: вход, поток ответа, карточки действий, формы, вкладки, источники, оценки. Chrome API подменяются. Строковые шаблоны CSS и HTML node считает выполненными строками, поэтому для `widget.js` честнее смотреть на покрытие ветвлений: 94%.

### Чем ещё проверяется качество

- **CI** (GitHub Actions, `.github/workflows/ci.yml`): Go с race detector, `go vet`, `gofmt`, pytest, проверка OpenAPI-контрактов, тесты и сборка web, подъём всего стека в Docker и live-проверка контрактов.
- **Eval AI-агента** (`apps/ai/eval/`): 68 размеченных кейсов и независимый holdout из 30. Проверяются поиск, источники, отказы, действия, противоречия и атаки; подробности в [README eval](../../apps/ai/eval/README.md).
- **Нагрузка** (`ops/load/`): k6 на 10/25/50 виртуальных пользователей, графики в презентации.
- **Ручная проверка** по ролям: [`docs/manual-testing.md`](../manual-testing.md).

Подробный отчёт по тестам backend (race detector, P0/P1-сценарии): [`backend-test-report.md`](backend-test-report.md).
