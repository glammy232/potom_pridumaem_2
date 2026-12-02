# CONTRIBUTING.md — Правила работы с Git-репозиторием

## 1. Назначение и область действия

Настоящий документ определяет обязательные правила работы с Git для всех участников команды. Проект использует **классическую модель ветвления Gitflow** (в формулировке Винсента Дриссена) и **спецификацию Conventional Commits 1.0.0**. Соблюдение этих правил обеспечивает предсказуемый процесс релизов, автоматическое версионирование и машиночитаемую историю коммитов.

**Ключевые принципы:**
- Ветки `main` и `develop` являются **защищёнными**. Прямые коммиты в них запрещены.
- Все изменения вносятся через отдельные ветки (`feature/*`, `release/*`, `hotfix/*`) и интегрируются через Pull Request (PR) / Merge Request (MR).
- Каждое сообщение коммита **ОБЯЗАТЕЛЬНО** должно соответствовать формату Conventional Commits.
- Перед созданием PR ветка должна быть синхронизирована с целевой веткой (через `rebase` или `merge`) и не содержать конфликтов.

## 2. Модель ветвления Gitflow

### 2.1. Постоянные ветки

| Ветка | Назначение | Правила |
|-------|------------|---------|
| `main` (или `master`) | Отражает **продакшн-код**. Каждый коммит соответствует выпущенной версии. | Принимает слияния только из `release/*` и `hotfix/*`. Каждое слияние помечается тегом семантической версии. |
| `develop` | **Интеграционная ветка** для следующего релиза. Содержит последние изменения в разработке. | Принимает слияния из `feature/*`, `release/*` (обратное слияние) и `hotfix/*`. |

### 2.2. Вспомогательные ветки

| Тип ветки | Префикс | Ответвляется от | Вливается в | Назначение |
|-----------|---------|-----------------|-------------|------------|
| **Feature** | `feature/*` | `develop` | `develop` | Изолированная разработка новой функциональности. |
| **Release** | `release/*` | `develop` | `main` **и** `develop` | Подготовка релиза: стабилизация, повышение версии, changelog. Новые фичи после ответвления не добавляются. |
| **Hotfix** | `hotfix/*` | `main` | `main` **и** `develop` | Срочное исправление критической ошибки в продакшене. Ответвляется от тегированного коммита на `main`. |

Структура модели наглядно представлена на классической диаграмме Gitflow.

### 2.3. Соглашения об именовании веток

- `feature/<краткое-описание>` — например, `feature/oauth-login`
- `release/<версия>` — например, `release/v1.2.0`
- `hotfix/<версия-или-описание>` — например, `hotfix/v1.2.1` или `hotfix/security-patch`

### 2.4. Команды workflow (вручную и через git-flow AVH)

Для автоматизации рекомендуется использовать CLI-инструмент **git-flow (AVH Edition)**, который оборачивает ручные команды в операции более высокого уровня.

**Feature:**
```bash
# Вручную
git checkout develop
git pull origin develop
git checkout -b feature/my-feature
# ... работа и коммиты ...
git checkout develop
git merge --no-ff feature/my-feature
git push origin develop
git branch -d feature/my-feature

# С git-flow
git flow feature start my-feature
git flow feature finish my-feature
```

**Release:**
```bash
# Вручную (сокращённо)
git checkout -b release/v1.2.0 develop
# повышение версии, обновление changelog
git commit -m "chore(release): prepare v1.2.0"
git checkout main
git merge --no-ff release/v1.2.0
git tag -a v1.2.0 -m "Release v1.2.0"
git checkout develop
git merge --no-ff release/v1.2.0
```

**Hotfix:**
```bash
# Вручную (сокращённо)
git checkout -b hotfix/critical-fix main
# исправление и коммит
git commit -m "fix(security): patch vulnerability"
git checkout main
git merge --no-ff hotfix/critical-fix
git tag -a v1.2.1 -m "Hotfix v1.2.1"
git checkout develop
git merge --no-ff hotfix/critical-fix
```

Использование флага `--no-ff` (no fast-forward) **обязательно** для слияний в `main` и `develop`: это сохраняет полную топологию истории веток и упрощает откат изменений.

## 3. Спецификация Conventional Commits 1.0.0

Все сообщения коммитов **ОБЯЗАТЕЛЬНО** должны соответствовать [спецификации Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/). Соглашение делает историю машиночитаемой, связывает её с **семантическим версионированием (SemVer)** и позволяет автоматически генерировать changelog и релизы.

### 3.1. Структура сообщения

```
<type>[optional scope]: <description>

[optional body]

[optional footer(s)]
```

- **`type`** — существительное, описывающее характер изменения (см. таблицу ниже). **Обязателен**.
- **`scope`** — фраза в скобках, описывающая затронутую часть кода (например, `auth`, `api`, `parser`). **Опционален**.
- **`description`** — краткое описание изменения. **Обязательно**.
- **`body`** — дополнительный контекст. Начинается через одну пустую строку после описания. **Опционален**.
- **`footer`** — ссылки на issues, критические изменения. Начинается через одну пустую строку после body. **Опционален**.

### 3.2. Типы коммитов

| Тип | Назначение | Влияние на SemVer |
|-----|------------|-------------------|
| `feat` | Новая функциональность | **MINOR** (`1.x.0`) |
| `fix` | Исправление бага | **PATCH** (`1.0.x`) |
| `perf` | Улучшение производительности | **PATCH** |
| `docs` | Только документация | — |
| `style` | Форматирование, пробелы (без изменения логики) | — |
| `refactor` | Рефакторинг без изменения поведения | — |
| `test` | Добавление или исправление тестов | — |
| `chore` | Обслуживание, зависимости, конфигурация сборки | — |
| `ci` | Изменения конфигурации CI/CD | — |
| `build` | Изменения системы сборки | — |
| `revert` | Откат предыдущего коммита | — |

Типы `feat` и `fix` имеют неявное влияние на SemVer; остальные типы не влияют на версию, если не содержат `BREAKING CHANGE`.

### 3.3. Критические изменения (Breaking Changes)

Критическое изменение (ломающее обратную совместимость) **ДОЛЖНО** быть обозначено одним из двух способов:
1. **Восклицательный знак** после типа/скоупа: `feat!: drop support for Node 6` или `feat(api)!: remove deprecated endpoint`.
2. **Футер**, начинающийся с `BREAKING CHANGE:`:
   ```
   feat: allow config object to extend other configs

   BREAKING CHANGE: `extends` key in config file is now used for extending other config files
   ```

Коммит с критическим изменением соответствует повышению **MAJOR**-версии (`2.0.0`).

### 3.4. Примеры корректных сообщений

```
feat(auth): add password reset flow
fix(parser): handle empty input correctly
docs: update README with installation steps
refactor(api): simplify error handling logic
perf(db): add index on user_id column
chore(release): prepare v1.2.0
feat!: remove deprecated /v1 endpoint
```

## 4. Стратегия слияния и разрешение конфликтов

- **Merge-коммиты (`--no-ff`)** **обязательны** при интеграции веток `feature`, `release` и `hotfix` в долгоживущие ветки. Это сохраняет полную топологию истории и делает откат целой фичи тривиальным.
- **Rebase** разрешён в **приватных feature-ветках** для поддержания линейной истории перед открытием PR, но **ЗАПРЕЩЁН** в ветках, которые уже отправлены в удалённый репозиторий и используются другими участниками.
- **Конфликты** должны быть разрешены локально до слияния PR. Ответственность за разрешение конфликтов с целевой веткой (`develop` или `main`) несёт автор PR.

## 5. Чек-лист Pull Request (PR) / Merge Request (MR)

Перед отправкой PR автор **ОБЯЗАН** убедиться, что:

- [ ] Ветка синхронизирована с целевой веткой (`develop` или `main`).
- [ ] Каждое сообщение коммита соответствует Conventional Commits (проверено локально через `commitlint`).
- [ ] Описание PR ясно объясняет изменение и ссылается на связанные issues.
- [ ] Проверки CI пройдены (если настроены).
- [ ] Получен как минимум один одобряющий review от мейнтейнера.

## 6. Официальные ресурсы (отраслевые стандарты)

### Gitflow
- **Оригинальная статья Винсента Дриссена**: [A successful Git branching model](https://nvie.com/posts/a-successful-git-branching-model/)
- **git-flow (AVH Edition)** — рекомендованный CLI: [https://github.com/petervanderdoes/gitflow-avh](https://github.com/petervanderdoes/gitflow-avh)

### Conventional Commits
- **Официальная спецификация 1.0.0**: [https://www.conventionalcommits.org/en/v1.0.0/](https://www.conventionalcommits.org/en/v1.0.0/)
- **Репозиторий спецификации**: [https://github.com/conventional-commits/conventionalcommits.org](https://github.com/conventional-commits/conventionalcommits.org)

**Соблюдение настоящего документа обязательно для всех участников команды.** По вопросам обращайтесь к тимлиду или назначенным мейнтейнерам.
