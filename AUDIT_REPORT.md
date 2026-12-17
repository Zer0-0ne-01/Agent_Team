# Аудит Agent Team Network AI · 17.12.2026

Локальный MVP можно показывать на данных CSV и исторических LTE. Для защиты рекомендуется заранее скачать LTE и демонстрировать OpenRouter отдельным запуском. Доступность бесплатного маршрута меняется.

## Исходное состояние и изменения

Чистый локальный main 799fa57 отставал на два коммита. Ветка fix/full-project-audit создана от origin/main 9ff72a0. [PR №42](https://github.com/Zer0-0ne-01/Agent_Team/pull/42) направлен в main. Основной коммит d2b8932, второй коммит добавляет этот отчёт. Слияние оставлено владельцу.

* В backend/main.py режим agents без внедрённых сервисов завершался ошибкой. backend/services.py связывает локальные роли анализа, подготовки данных, прогноза last-value и проверки в дочернем процессе. Проверка повторно читает CSV, сверяет хеш, горизонт, значения, баланс, ёмкости, недоступность, перегрузки и необслуженный спрос. Таймаут 30 секунд. backend/context_search.py исключает служебные деревья до обхода.
* backend/schemas.py, orchestrator.py, main.py и frontend/src/components/FinalReport.tsx устраняют противоречие между failed и approved. Проверки требуют строгих логических значений. Отрицательный результат блокирует одобрение. В backend/forecasting.py и csv_pipeline.py добавлен RMSE.
* backend/router.py и smoke.py добавляют добровольную проверку трёх ролей с JSON и Pydantic. Веб-режим не отправляет пользовательские задачи в OpenRouter. Прогноз, метрики и решение вычисляет локальный код.
* pytest.ini устраняет конфликт двух test_agent.py. tests/test_release.py проверяет повторное открытие SQLite, работу ролей, запрет кода, таймаут, отрицательный результат, ошибки API и отказ от платной модели. Расширены .github/workflows/backend-ci.yml и .gitignore. Добавлены tools/check_secrets.py и start_site.py. Обновлены README.md и backend/README.md.
* Ruff исправил импорты, обработку времени и оформление в ai_data_analyst/{analyst,visualization}.py, ai_data_analyst/tests/test_{agent,api_integration,orchestrator_integration}.py и data_generator/{generate_data,validate_data}.py. Полный список даёт git diff --name-status 9ff72a0 HEAD.

## Проверки

GitHub Actions на d2b8932 — PASS. [Backend quality](https://github.com/Zer0-0ne-01/Agent_Team/actions/runs/50123638462) и [Demo Pages](https://github.com/Zer0-0ne-01/Agent_Team/actions/runs/50123638594) завершены успешно. GitHub подтвердил отсутствие конфликтов с 9ff72a0.

| Проверка | Статус | Наблюдение |
|---|---|---|
| pytest | PASS | 84 теста backend, Analyst, ML, подготовки данных, симулятора и интеграции. Предупреждения Starlette TestClient и кэша pytest Windows |
| Ruff, pip check, data_generator/validate_data.py | PASS | Проверены также Analyst, генератор и запускатель |
| Vitest, TypeScript, build, build:demo | PASS | 59 тестов в 10 файлах, обе сборки завершены |
| Windows | PASS | Python 3.15.2 в существующем venv, Node 26.13.1, npm.cmd, npx.cmd, pnpm 11.25.0, установка по lockfile. Кириллица в пути, пробелы в путях БД и моделей |
| Чистая установка в длинном пути с пробелами | SKIPPED | Весь checkout не переносился. Системный py в ограниченной среде недоступен, использован python.exe из venv |
| HTTP | PASS | Vite 5173, health, docs, OpenAPI, список сценариев, станции, POST 202, опрос, результаты, 404 и 422 на FastAPI 8000 |
| Сценарии | PASS | normal завершён, peak, event, station_failure, lte_latest, lte_peak завершены с предупреждениями. По 10 прогнозов CSV и 73 LTE. Статус проверки computed |
| LTE | PASS | Архив Zenodo скачан, сверена MD5, извлечён CSV. Топология LTE отсутствует, симуляция для него не проводится |
| Edge через Playwright | PASS | Главная, Demo, Live, создание peak на 30 минут, карта и график видимы, отчёт, скачивание и разбор JSON. В этом сценарии 0 переносов. Нет ошибок консоли при штатной работе. При 503 метрики пусты. На 320, 390, 768 и 1440 ширина документа совпала с окном |
| Все кнопки на каждом устройстве | SKIPPED | На четырёх ширинах проверен дашборд, основной маршрут пройден на десктопе |
| OpenRouter, первая проба | FAIL | Валидный ответ только Data Engineer. Причина двух других сбоев не разделена между транспортом и форматом |
| OpenRouter, повторный запуск | PASS | openrouter/free, три роли с рекомендациями, передача контекста, числовой прогноз, симулятор и Reviewer завершены. До двух запросов на роль, лимит ответа 256 токенов первоначально и 384 при повторе. Ошибки 429, таймаут и неверный JSON проверены имитацией |
| Безопасность | PASS | git diff --check и сканирование индекса перед коммитом. Проверены шаблоны токенов и значения ключей из окружения без вывода. Глубокий анализ всей истории и CVE зависимостей не выполнен |
| Docker, infrastructure, запуск недоверенного кода | SKIPPED | Docker CLI и конфигурация отсутствуют, отдельного каталога infrastructure нет. Дочерний процесс выполняет только проверенный модуль проекта, изоляции для произвольного кода нет |

## ML на отложенной выборке

PASS. ml.train.train_forecaster выбрал HistGradientBoosting по validation. Выполнены сохранение и загрузка joblib, ml.predict.predict_forecast вернул по 10 прогнозов. Разбиение и формулы не менялись. Ошибки указаны в Мбит/с.

| Минуты | N | MAE | MAE baseline | RMSE | Precision | Recall |
|---|---|---|---|---|---|---|
| 15 | 12530 | 16.707392 | 23.618446 | 21.726711 | 0.884919 | 0.887250 |
| 30 | 12530 | 17.163639 | 31.656751 | 22.446362 | 0.879897 | 0.899368 |
| 60 | 12520 | 17.519000 | 53.430311 | 23.848252 | 0.884298 | 0.902002 |

Эти результаты относятся к отдельному обучению. Дашборд использует last-value. OpenRouter даёт рекомендации, генерация патчей из ml/agent.py в сквозной тест не входит. Восстановление завершённых результатов проверено. Возобновление прерванных фоновых задач после падения сервера не реализовано. Статусы Actions и конфликтов проверяются на странице PR для текущего SHA.

## Запуск из PowerShell

```powershell
py start_site.py --install --lte
# Если py недоступен и venv уже существует
.\.venv\Scripts\python.exe start_site.py --install --lte
```

Используйте одну команду. Откройте http://127.0.0.1:5173/#/live/tasks и http://127.0.0.1:8000/docs. Для повторного запуска достаточно start_site.py без аргументов. Для локальных ролей задайте AGENT_TEAM_EXECUTION_MODE=agents до запуска. Отдельная команда .\.venv\Scripts\python.exe -m backend.smoke использует настройки OPENROUTER из окружения. Подробности в README.
