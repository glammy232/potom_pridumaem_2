# Сервер: Extraction v1 и обновление черновика

Дата: 11.12.2026. По прямой команде пользователя текущая локальная интеграция выложена на https://31.77.129.64/#/. Git commit/push/approve/merge не выполнялись.

## Состав

Релиз /opt/payments/releases/extraction-refresh-20261211: актуальный frontend с сеткой главной и исправлениями чатов, backend/API, DB-102 с локальными исправлениями, миграция 0006, RAG v3/Extraction v1 Димы, backend-мост initial/refresh_preview, приватные context-status/preview/apply/dismiss и audit/provenance.

В боевом окружении подключён GigaChat-2-Max, PostgreSQL, реальные объявления/чаты/изображения. Восемь draft-сценариев RAG автоматически не опубликованы: runtime использует базовый контекст и published-only политику. Денежное исполнение виртуальное.

## Проверка после выкладки

Health HTTPS OK, payments/nginx active, новый frontend index и assets доступны. Два синтетических аккаунта: публикация изображения → человеческий чат → согласованные 42000 ₽ вместо цены объявления 45000 ₽ → личный договор со сводкой и одним вопросом. Второй участник не видит черновик/личный context-status. Повторный вход открывает тот же договор.

Новая договорённость на 41000 ₽ → has_updates → structured preview → прежние terms остаются 42000 ₽ → selected apply amount_minor → 41000 ₽, evidence сохранено, обработанные сообщения больше не считаются новыми. Последний полный прогон 29.8 s, без retry. Тестовые объявления архивированы. Подписей и платежей не выполнялось.

Перед успешным повторным прогоном один refresh-preview вернул 503; текущие условия не менялись. Повторный отдельный вызов на том снимке прошёл, затем прошёл новый полный прогон. Первопричина первого отказа не установлена, не объявляется исправленной. Стабильность JSON/извлечения живой модели остаётся предметом приёмки с Димой. Сохранён итоговый server-extraction-smoke-2026-12-11.json (синтетические данные).

## Что пока нельзя потыкать через интерфейс

Карточка «В переписке появились новые сообщения» и экран diff/выбора изменений ещё не подключены к frontend. Их backend уже работает и проверен через HTTPS API. В браузере доступен новый initial extractor: объявления → чат → «Предложить договор» → личное интервью. После отправки черновика контрагенту прежняя версия не обновляется этим API.

Госключ не подключён; расширенная live-приёмка всех сценариев не закрыта.

## Копия и откат

Копия до остановленной миграции: /var/backups/payments/extraction-refresh-20261211-114131/database.dump. Сохранены marketplace.conf/nginx.conf и готовые rollback-service.conf/rollback-nginx.conf. Совместимый старый код: /opt/payments/releases/rollback-marketplace-20261211-114131, проверка Store допускает 0005/0006.

Для отката кода: остановить payments; восстановить rollback-service.conf в /etc/systemd/system/payments.service.d/marketplace.conf и rollback-nginx.conf в /etc/nginx/sites-enabled/payments; nginx -t; systemctl daemon-reload; systemctl restart payments; systemctl reload nginx; проверить /health. Новые таблицы не удалять. Не делать downgrade заполненной 0006. Полное восстановление дампа — отдельная аварийная операция с потерей более новых записей.

Секреты остаются в /etc/payments/backend.env. Изображения — /var/lib/payments/marketplace-uploads. Релиз использует прежнюю venv по неизменённому uv.lock. Манифест SHA-256 — release-manifest.json в релизе.
