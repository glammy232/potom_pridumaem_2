# AI/RAG: передача Extraction v1 с интеграционными правками

Ответственный: Дима. База: develop ed92e7c70c567f32f2674c43596e0befe6681aed. Папка содержит итоговые AI-файлы, а не патч, который надо применять поверх них.

Включены Extraction v1 и RAG v3; общий внешний контракт — shared/models/extraction.py и JSON Schema. Backend Кирилла нормализует свой снимок перед вызовом. Вход: настоящие ID/seq/время/роли, hash, версия объявления, current_draft с manual_fields и field_revisions. Ответ: status/evidence/alternatives для каждого поля, source_hash, scenario_id + scenario_version, unsupported_conditions и один следующий вопрос. Модель не пишет БД и не применяет изменения.

Локальные дополнения к исходной поставке Димы:

- published-only gate для всех ролей KnowledgeBase, не только выбора сценария в extractor. Для тестов draft-сценариев требуется явный review_drafts=True. Все восемь сценариев остаются draft.
- pricing_mode=fixed/from в ListingSnapshot и схеме, уточнение в extraction.system.md: цена «от» не итоговая согласованная сумма.
- Тесты обычного retrieval не ожидают unpublished сценарий; отдельные review-тесты включают draft явно.

Проверки: pytest -q tests/ai_integration; python -m scripts.run_chat_extraction --output report.json. Не путать recorded 7/7 с live-метриками. Живой published-only smoke: строгий runner 2/3 — rental добавляет валидное listing evidence при правильных цене/залоге. В service модель предлагает срок приёмки по сроку сдачи как proposed, что блокируется apply; семантику следует улучшить. В sale вопрос должен лучше учитывать обращение «вы». Результаты и исходный fail в reports пакета, не менять его на passed без согласования критерия.

Продолжение Димы: согласовать допустимость дополнительных источников, прогнать все 7 live и refresh/manual/conflict/injection. Backend/API/миграции в этой папке отсутствуют и принадлежат другим ответственным. Не публиковать draft сценарии только ради зелёного сценарного теста.
