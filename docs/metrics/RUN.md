# Новый прогон

Установить зависимости командного checkout: `uv sync --extra dev --extra ai --locked`. Нужен код, совместимый с source-manifest и runtime PR#84/#86 (DeepSeek transport, early review, verifier0.2.3/25с). Если исходники отличаются — записать новый manifest, не приписывать им старые результаты.

Офлайн без сети: `python docs/metrics/check_results.py`.

G1,50 реальных API сценариев:
```
uv run --extra dev --extra ai python docs/metrics/g1-50/run_portable.py --source . --env-file /защищённый/ai.env --output /новый/g1-run
```

Challenge,200 одним процессом (сохраняет API pacing; около20мин):
```
uv run --extra dev --extra ai python docs/metrics/critic-200/run_portable.py --source . --env-file /защищённый/ai.env --output /новый/critic-run
```
Запись runner.py — точный серверный вариант с путями release и /etc/payments/backend.env; для переносимого запуска использовать run_portable.py. Он читает только DEEPSEEK_* и принудительно использует новую SQLite. Всегда новый output-каталог. Dataset SHA должен совпасть с протоколом до вызовов. Нельзя пересоздавать корпус после результата.

Зафиксированный серверный challenge выполнен4 изолированными50-case когортами с одинаковым source; исходные подкорпуса/протоколы в cohort-1..4, все200 имеют уникальныеID. Для параллельного повтора запустить portable runner отдельно на каждом подкорпусе с --corpus cohort-N/corpus.json --protocol cohort-N/protocol.json и отдельными output. Это не benchmark пропускной способности, лимиты продукта не отключались.

Финансовые traces не требуют ключей; их ledger/replay проверяет check_results.py. Новое исполнение проводить только в тестовой среде тем же engine с явными ролями; не отправлять подписи/платежи в production. Тестовую SQLite, ключи и cookies в результаты для Git не переносить.
