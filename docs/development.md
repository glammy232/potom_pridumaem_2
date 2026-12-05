# Локальная установка и проверки

Регламент Git: [CONTRIBUTING.md](../CONTRIBUTING.md) в корне. DO-001 — [issue #25](https://github.com/glammy232/potom_pridumaem_2/issues/25).

Интегрированная сборка v0.2.0 включает bootstrap, Python runtime, общие модели, AI, БД и frontend. Зависимости устанавливаются из корневого uv.lock и frontend/package-lock.json. Краткий маршрут знакомства с продуктом — в [README](../README.md).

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

checks.yml запускает SQLite, PostgreSQL и frontend на PR в develop/main, а также на push в эти ветки. Состояние конкретной ветки проверяйте в GitHub Actions; workflow-файл сам по себе не подтверждает успешный прогон. Для v0.2.0 SQLite, PostgreSQL и frontend прошли CI. Настройки защиты веток существуют отдельно от workflow.

Настройку branch protection/required checks выполняет мейнтейнер с admin-доступом. Перед merge нужны установленные репозиторием проверки и approving review. Имена jobs: backend-sqlite, backend-postgres, frontend. Изменение README или CI-файла не меняет права доступа и правила защиты.
