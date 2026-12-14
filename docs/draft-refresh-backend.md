# Backend и БД: обновление личного договора из человеческого чата

Дата: 11.12.2026. Реализовано локально в feature/marketplace-local-integration. Рабочий сервер остаётся на 0005; код проверяется на серверном PostgreSQL в отдельной review-копии и случайных временных схемах. Выкладка/approve/merge не выполнялись. В ходе работы получен PayScrow-Extraction-v1.zip Димы; его extraction + RAG v3 применены локально и состыкованы с backend.

## Что реализовано

- Снимок источников формирует backend: неизменяемая версия объявления, сообщения с настоящими ID/авторами/временем и канонический SHA-256. Системные события не вызывают новых уведомлений. Учитываются новые реплики и изменение listing revision.
- Новый снимок содержит до 1000 человеческих сообщений и до 120000 байт исходного содержимого. При превышении источник явно incomplete, extraction запрещён. Это безопасное ограничение, не полноценный анализ неограниченной истории. Старый initial-вход тоже больше не ограничен молча последними 100 сообщениями; для общего интервьюера по-прежнему действует его прежний лимит 7400 символов и ручной fallback.
- Строгие Pydantic input/output для structured extraction. Backend сверяет шаблон/hash, разрешённые поля DSL, суммы/даты, ID/цитаты и revision источников. Для agreed требуются сообщения обоих реальных участников. Эта структурная проверка не доказывает смысл согласия — его корректность отдельно проверяется на AI-кейсах.
- Preview не меняет terms. Apply принимает только выбранные agreed-поля, валидирует совокупность условий, проверяет expected_revision, TTL и права. Proposed/listing_only/conflict не становятся согласованными условиями через apply. Пользователь может отдельно уточнить их в существующем интервью.
- Ручные изменения через интервью/формы имеют provenance=manual; сервис отслеживает draft_revision при изменении terms и значимых данных. Preview показывает current_origin, а без выбора поле не меняется. Ручное поле можно заменить только явным выбором соответствующего изменения.
- Хранятся отдельные analyzed/applied/dismissed snapshots. «Проанализировано» не означает «применено». При открытии статус возвращает незавершённый актуальный preview для восстановления интерфейса.
- Идемпотентность preview/apply/dismiss: тот же ключ с тем же payload возвращает прежний результат, с другим payload даёт 409. Изменения в параллельной вкладке дают revision conflict. Сообщения во время вызова модели не отмечаются обработанными.
- Составленный, отправленный, подписанный или запущенный договор этим API не изменяется. Пока модель вызывается, DB-транзакция закрыта; её сбой не теряет условия.
- Личные evidence/provenance не показываются контрагенту в существующих GET/list deals. Все refresh-операции доступны только владельцу личного черновика и участнику исходного чата.
- История ревизий условий хранится как закрытые audit-документы draft-revision:{deal_id}:{revision}. Текущий deal остаётся источником terms; новая копия условий в assistant_sessions не создаётся.

## Миграция 0006 — работа по хранению за Егора

Новые таблицы:

1. draft_context_states: deal_id PK/FK, owner_id, conversation_id, baseline, analyzed, applied, dismissed (JSON/JSONB).
2. draft_refresh_previews: immutable snapshot, base_revision, idempotency_key/request_hash, status pending/completed/failed/applied, extraction result, diff, applied response, created_at/expires_at. UNIQUE(deal_id, idempotency_key), CHECK статуса/ревизии, индекс по deal_id/created_at.

Snapshot/provenance/diff валидируются backend. JSON выбран для версионируемого AI-контракта; это не неограниченный произвольный payload клиента. PostgreSQL/SQLite используют одну схему. Сериализация операций наследует существующий DB mutex Store.transaction. Масштабирование на отдельные блокировки объектов — последующая задача, не смена механизма внутри DB-102.

0006 не меняет семантику legacy add_extraction и его курсора. Для нового workflow используются отдельные таблицы, потому что legacy add_extraction одновременно сохраняет результат и продвигает исходный снимок. Начальная baseline для старого черновика берётся из его старой assistant_session, а не из последнего чата при первом GET — иначе терялись бы уже накопившиеся новости.

Downgrade отказывается удалять заполненные refresh-таблицы. PostgreSQL откатывает всю транзакцию неудачного каскадного downgrade, SQLite — не все DDL; тест DB-102 уточнён с учётом этого различия. Не делать downgrade заполненных таблиц ради отката кода. Перед выкладкой нужна резервная копия и совместимый план отката, учитывающий Store.initialize с новой head 0006.

## API

Все запросы требуют текущую авторизацию, мутации — допустимый Origin и Idempotency-Key. Ответы в существующем envelope data/error/request_id.

### GET /api/v1/deals/{deal_id}/context-status

Не вызывает модель и не меняет terms. При необходимости один раз инициализирует baseline. Возвращает:

- draft_revision;
- has_new_messages, listing_changed, has_updates (с учётом dismissed снимка);
- analyzed_source_max_seq, applied_source_max_seq, latest_source_max_seq;
- notification_key (hash текущего снимка), source_complete;
- extractor_available, can_refresh;
- task_status: pending/idle;
- latest_preview — актуальный не применённый и не истёкший preview либо null;
- field_provenance для владельца.

Предлагаемая карточка в личном AI-интервью: «В переписке появились новые сообщения. Проверить, изменились ли условия договора?» → «Проверить обновления» / «Пока оставить». До разбора не утверждать, что условия действительно изменились.

### POST /api/v1/deals/{deal_id}/refresh-preview

```json
{"expected_revision": 3}
```

Синхронный AI-вызов до 60 секунд вне транзакции. Возвращает preview_id, base_draft_revision, status, source_hash, source_max_seq, source_complete, changes, result, expires_at. Срок жизни preview — 15 минут (техническая настройка, не метрика кейса).

В change: field, previous_value, candidate_value, candidate_status, evidence, current_origin, alternatives, requires_confirmation, selectable. Возвращаются и неподтверждённые кандидаты, но они selectable=false. Unsupported conditions также блокируют selectable. Совпадающие agreed-значения не создают фиктивный diff.

После успешного анализа продвигается только analyzed. До apply текущий договор не меняется. Если новее изменился черновик — preview помечается failed и возвращается 409. Неудачный AI-результат не продвигает analyzed.

### POST /api/v1/deals/{deal_id}/refresh-apply

```json
{"preview_id":"uuid","expected_revision":3,"selected_fields":["amount_minor"]}
```

Список содержит только поля из сохранённого selectable diff. Передавать произвольные значения нельзя. Проверяются взаимозависимые поля и, для аренды, порядок начала/передачи/конца даже в неполном черновике. Возвращаются terms, draft_revision, field_provenance, applied_fields и актуальный context.

Пустой selected_fields завершает просмотр без изменения terms/revision и без продвижения applied. Analyze уже зафиксирован; dismissed — отдельное действие до анализа. Ручные/отклонённые поля сохраняются. Новые сообщения после snapshot остаются has_updates=true. Повтор с исходным ключом идемпотентности возвращает исходный ответ, даже если позже пришли новые сообщения; для свежего статуса делать GET.

### POST /api/v1/deals/{deal_id}/refresh-dismiss

```json
{"notification_key":"hash-из-context-status"}
```

Откладывает только показанный снимок. Новое сообщение/правка объявления снова дают уведомление. Stale notification_key возвращает 409; повтор исходного запроса с тем же ключом возвращает прежнее подтверждение.

### Основные ошибки

404 DRAFT_NOT_FOUND/PREVIEW_NOT_FOUND — чужие либо отсутствующие объекты; 409 REVISION_CONFLICT/IDEMPOTENCY_CONFLICT/BUSY/DRAFT_NOT_EDITABLE/PREVIEW_EXPIRED/PREVIEW_ALREADY_APPLIED; 422 SOURCE_INCOMPLETE/INVALID_SELECTION/INVALID_TERMS/IDEMPOTENCY_KEY_REQUIRED; 503 EXTRACTOR_UNAVAILABLE/EXTRACTION_FAILED. HTTP-проверки Pydantic используют действующий формат обработки приложения.

## Точка подключения Димы

```python
# В конфигурации приложения после создания настоящего адаптера:
app.state.chat_extractor = async_extractor

async def async_extractor(payload: ExtractionInput):
    # payload.model_dump(mode='json') — доверенная структура,
    # sources.* — недоверенные данные источников.
    return ExtractionResult(...)  # либо dict той же схемы
```

ExtractionInput/ExtractionResult: backend/draft_refresh_models.py. Функция не получает Session или произвольный SQL. Участники/роли/allowed_fields назначены backend. В ответе scenario_id без .v1 и scenario_version отдельно. Три совместимых синтетических примера input/expected: shared/examples/chat-extraction-v1/{sale,rental,service}.json. Они не являются результатами живой модели.

BackendChatExtractor автоматически создаётся в lifespan приложения при AI_PROVIDER=gigachat и использует тот же транспорт, что интервьюер. Он нормализует внутренний snapshot к shared.models.extraction.ExtractionRequest: city_id → city, provenance → field_revisions, сохраняет ID/время/роли. Тот же extractor вызывается при initial и refresh_preview. Первично в terms переносятся agreed-поля; неподтверждённое хранится как candidates/конфликты для уточнения. При fixture-provider без явно назначенного callable context-status показывает extractor_available=false/can_refresh=false, а preview возвращает 503. Секреты и production-тестовый агент не добавлялись.

## Разделение ревью

Егору проверить только миграцию/metadata, FK/UNIQUE/CHECK, отказ downgrade, JSONB, курсоры и storage/mutex. Кирилл отвечает за owner/conversation-проверки HTTP, bootstrap, оркестрацию, ревизии интервью, идемпотентность и гонки API; Дима — за AI-контракт и RAG. Сравнить с серверным snapshot до этой задачи, а не пытаться второй раз применить исходный DB-102 поверх интеграции.

Существующий PR #61 остаётся Draft. Новый пакет не означает approve исходного PR и не является командой сливать его. source в пакете — текущий backend snapshot без секретов, frontend и БД; узкий patch — только дополнения этой задачи к прошлой локальной интеграции. Ранее сделанные DB-102 исправления в source сохранены.

## Что ещё не сделано

- Расширить live-приёмку extractor на все семь кейсов, несколько повторов и обновление реальных черновиков; точность не считать доказанной по трём примерам.
- Карточка новых сообщений и diff/apply в frontend. Backend-контракт для неё готов.
- Неограниченная история: сейчас явный лимит и SOURCE_INCOMPLETE, без скрытого усечения.
- Фоновая очередь задач, возобновление после рестарта и очистка устаревших preview/audit; pending после аварии ограничен expires_at, для нового запуска нужен новый ключ.
- Политика редактирования/удаления человеческих сообщений: текущая модель append-only.
- Новая версия уже составленного/отправленного договора, интеграция Госключа и юридическая оценка.

Эти пункты не закрыты фактом готовности DB/API. Рабочий сервер и ранее скачанный ZIP остаются прежними.


## Подключение поставки Димы и локальные исправления

Применён extraction-with-rag3.patch из PayScrow-Extraction-v1.zip. Полный исходный архив сохранён без правок в «скинули». Дополнительно к нему:

1. Backend-мост преобразует snapshot и возвращает проверяемый результат, не передавая DB Session агенту. Внутренние backend DTO нужны для хранения richer snapshot; внешний AI-контракт — shared.models.extraction, не второй независимый AI-протокол.
2. В Message evidence учитывается seq, listing evidence — ID/revision и допустимое представление цены. В initial сохраняются field_sources и закрытые extraction_candidates; вторая сторона их не получает.
3. Проверка публикации распространена на KnowledgeBase.retrieve всех ролей: прежняя поставка выключала draft-сценарии в extractor, но обычный query-based retrieval ещё мог выбирать их chunks. Теперь default только published; review_drafts=True разрешён для явных тестов. Все восемь сценариев по-прежнему draft и автоматически не опубликованы.
4. В ListingSnapshot добавлен pricing_mode=fixed/from с default fixed. Без этого мост терял «цену от», хотя промпт требовал различать её. JSON Schema обновлены. Правило не подставлять «цену от» как итоговую продублировано в промпте.
5. Runtime-аудит хранит model_version из окружения, SHA-256 extraction-промпта, corpus_version, schema_version и published_only; без секретов и без добавления сырого чата в логи. Метаданные сохраняются отдельными закрытыми документами для initial/preview.

## Подтверждения проверок

- Общий локальный прогон после подключения Димы: **827 passed, 9 subtests passed** (backend + AI). После последних уточнений проверки цитат и runtime-аудита повторён целевой набор backend refresh + AI; итог фиксируется в TEST-RESULTS.md пакета.
- Отдельный backend refresh-набор до добавления части Димы: 23 passed на SQLite и PostgreSQL. Миграции/storage/API на PostgreSQL: 47 passed. Итоговый прогон с мостом и частью Димы фиксируется отдельно.
- Recorded runner Димы: 7/7. Это проверка записанных ответов и валидаторов, не живой модели.
- Живой GigaChat в review-копии, published_only, три синтетических типа: продажа и услуга прошли строгий runner; аренда вернула корректные 32000 ₽/месяц и нулевой залог, но exact-set проверка источников упала из-за дополнительного валидного listing evidence у суммы. Итог строгого сравнения **2/3**, не 3/3. Отчёт сохранён без перезаписи исходной оценки.
- Дополнительные наблюдения live: в услуге модель предложила acceptance_deadline_at по фразе о сдаче сайта. Статус proposed не позволяет apply, и следующий вопрос уточняет приёмку, но семантику срока нужно улучшить. В продаже вопрос сформулирован через «покупатель» вместо обращения «вы»; это отдельный вопрос качества фразы.

Результаты live не подтверждают юридическую пригодность или готовность всех сценариев. Рабочий payments.service и его PostgreSQL public-схема не переключались: тесты БД используют случайные test_* схемы, которые удаляются фикстурами.


## Итог текущей передачи

Финальные результаты: TEST-RESULTS.md в пакете. PostgreSQL 52 passed; последние initial/refresh/provenance — 3 passed SQLite и PostgreSQL. Финальный целевой refresh+AI 212 passed, 9 subtests. UI карточки новых источников ещё нет. Runtime-аудит и draft history включены. Миграция 0006 не выложена в production.


## Уточнение ролей пользователя

Егор отвечает только за БД. Для передачи подготовлены три непересекающихся overlay: Egor-DB, Dima-AI и Kirill-Backend. Старый общий Egor-backend-extraction-refresh ZIP — контекст интеграции, не список backend-файлов для Егора. Для коммитов использовать новое раздельное распределение.
