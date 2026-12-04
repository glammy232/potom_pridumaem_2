# Локальная установка и проверки

Регламент Git: [CONTRIBUTING.md](../CONTRIBUTING.md) в корне. DO-001 — [issue #25](https://github.com/glammy232/potom_pridumaem_2/issues/25).

Этот PR содержит bootstrap и проверки. Python runtime, shared-модели, AI, БД и frontend приходят из PR #30–42. Сам по себе bootstrap не содержит приложения; для чистого сквозного запуска сначала интегрируются согласованные задачи. Frontend lockfile уже в FE-101 PR #35, повторно не копируется.

## Python

Python >=3.12; CI использует 3.13 и uv 0.13.10. Из корня:

```sh
uv sync --extra dev --extra ai --locked
uv run --locked --extra dev --extra ai pytest -q
```

Ключи GigaChat не нужны: тесты используют fixture/подставной транспорт. Живые регрессионные прогоны с токенами выполняются отдельно. Не называть fixture live-результатом. `.env.example` содержит пустые реквизиты; реальный `.env` игнорируется.

Локальная база: экспортировать DATABASE_URL=sqlite:///./backend-dev.sqlite3, выполнить `uv run alembic upgrade head`, затем `AI_PROVIDER=fixture uv run uvicorn backend.app:app --reload`. Alembic сам .env не читает; не переносить production URL в тесты.

Для PostgreSQL задать TEST_DATABASE_URL только отдельной тестовой базы и запустить тот же pytest. Тесты создают/удаляют собственные схемы. CI поднимает отдельный postgres:17 service с одноразовыми публичными тестовыми реквизитами. Оба варианта pytest обязательны для изменений схемы/денег.

## Frontend

Node 24 в CI. Из frontend/:

```sh
npm ci
npm test
npm run build
```

Build включает TypeScript. Внешние AI-ключи frontend не получает. Browser/live smoke не подменяется проверкой сборки.

## CI и защита

checks.yml запускает SQLite, PostgreSQL и frontend на PR в develop/main, а также на push в эти ветки. Конфигурация Actions — не подтверждение зелёного CI и не защита веток. При непринятых runtime-зависимостях bootstrap PR остаётся draft; проверки не пропускают отсутствующий код искусственно.

Настройка branch protection/required checks и approving review требует мейнтейнера с admin-доступом. У текущей учётной записи push-доступ без admin; защита в этой задаче не настроена. Ожидаемые checks после интеграции: backend-sqlite, backend-postgres, frontend. Статус DO-001 остаётся частичным до фактического CI/review и настройки защиты.
