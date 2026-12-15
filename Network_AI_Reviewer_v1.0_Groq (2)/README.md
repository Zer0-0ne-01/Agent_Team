# Network AI — AI Reviewer / Independent Evaluation
**Ветка:** `feature/network-reviewer` (локальная, без удалённого репозитория). Python 3.10+; только стандартная библиотека. Автономный интеграционный пакет.

## Запуск (Windows / Linux)
Из корня пакета:
```bash
python -m benchmark.run results
python -m unittest discover -s tests -v
```
В PowerShell тоже выполняются эти команды. Установка зависимостей не нужна.
`results/results.csv` — 15 контрольных задач: статус, причина, число итераций и измеренное время (мс).
`results/summary.json` — фактические метрики на небольших синтетических контрольных примерах.
`results/revision_trace.json` — две итерации с дефектом временной утечки.
`results/unittest.log` — фактический вывод тестов самого Reviewer.

## Подключение к командному проекту
* Developer возвращает `Patch(diff, changed_files, summary)`; не получает контрольные ответы, доступ к benchmark, fixtures, tests или Reviewer. Оркестратор передаёт только замечания, не скрытые ожидаемые ответы.
* Runner — доверенный сервис, принадлежащий не Developer. Передаёт `RunnerReport` с идентификатором запуска, SHA-256 исходного diff, типом запуска, кодом завершения, фиксированными проверками, метриками и путями артефактов. Поля не должны извлекаться из stdout изменённого кода. Runner самостоятельно проверяет allow-list, patch, символьные ссылки, изоляцию и ресурсы; отчёт связывается с точным проверенным патчем. Не выставлять actual_run/isolated со слов агента.
* Run изменённого кода — только в контейнере без сети, секретов, Docker socket, с read-only независимыми тестами, непривилегированным пользователем и лимитами. Пакет **не реализует Sandbox Runner** и не запускает неизвестный код. Для контрольных задач используйте адаптер, который вызывает кандидат через изолированный Runner (а не импортирует его на хосте). Доверенная эталонная модель импортируется только для локального benchmark.
* `network_reviewer/orchestrator.py::review_cycle` — интерфейс для оркестратора; проверяет разрешённые пути до Runner, не более двух доработок. При отказах статусы не подменяются. Внешний оркестратор хранит task_id и историю. Каталог обязательных проверок — `contracts.MANDATORY`. Протокол результата: status, issues (severity, file, description), required_changes, evidence.
* Live Runner должен передать `metrics={"forecast": compare_holdout(rows), "simulation": simulation_metrics(before, after)}`. Для каждой метрики обязательны полные наблюдения на всех трёх горизонтах; модель и baseline оцениваются на одних и тех же фактах. Дополнительно применяйте audit_split к split manifest и храните его у Runner. Требуется утверждение названий полей с ML Engineer.
* `benchmark.acceptance.run_checks(candidate)` принимает объект адаптера с операциями clean(rows), features(history, cutoff), baseline(history, cutoff), forecast(history, cutoff, station_id, capacity, horizon, known_events=()), simulate(stations, links). Схемы входов/выходов отражены в fixtures и коде acceptance. Файлы в замечаниях — условные имена модулей, адаптируйте их к реальным путям.
* **Контрольный набор закрыт от Developer** только организационно/в изолированной среде: архив предназначен для Reviewer. При интеграции храните независимый набор вне workspace Developer; не отправляйте этот архив агенту или в область его записи.

## Реальный LLM
Укажите переменные окружения REVIEWER_LLM_ENDPOINT (полный HTTPS URL chat-completions API), REVIEWER_LLM_MODEL, REVIEWER_LLM_API_KEY. Не кладите ключи в Git или diff. Отправка приватного кода и данных внешнему провайдеру допустима только по согласованию команды; в diff не должно быть секретов или персональных данных.

```python
from network_reviewer.llm import LLMClient
from network_reviewer.orchestrator import review_cycle
# developer / runner — доверенные интеграционные адаптеры команды.
# result = review_cycle(task=task, criteria=criteria, allowed_files=allowed,
#                       developer=developer, runner=runner,
#                       llm=LLMClient.from_env(), live_llm=True)
```

LLM получает sanitized diff и доказательства, отвечает JSON. Некорректный JSON, ошибка HTTP, отсутствие LLM, отсутствие изоляции, обязательного теста или метрик, неверный hash и провал проверки исключают approved. Даже благоприятный ответ LLM не отменяет gate. Смена конкретных файлов в отчёте должна быть подтверждена доверенной частью Runner. Цели recall/precision/reduction отмечаются как предупреждения; ухудшение MAE относительно baseline требует изменений. LLM может добавить замечания.

## P0: отдельный агент событий
`network_reviewer/events.py` — входной CSV от источника (в пакете демонстрационный источник fixtures/events_source.csv), проверка схемы, станции, временной зоны, интервалов, единиц Mbps, устранение идентичных дублей, блокировка публикации при ошибке, атомарное сохранение events.csv. ML Engineer получает файл + SHA-256 из результата ingest; known_events(path, cutoff) исключает события, которые ещё не были известны на момент прогноза. Схема event_id, station_id, start_at, end_at, known_at, extra_demand_mbps — предложенная для согласования. Доступ к внешнему реальному источнику не предоставлен.
```python
from network_reviewer.events import ingest, known_events
artifact = ingest("fixtures/events_source.csv", "results/events.csv", {"A", "B"})
assert artifact["status"] == "ready"
available = known_events(artifact["output"], "2026-01-01T10:00:00Z")
```
При rejected ML Engineer не должен использовать прежний файл как новый результат.

## Границы текущей версии
Автономная разработка: исходного репозитория, ключа LLM, контейнерного Runner и командной ML-модели нет. Реальная интеграция, live LLM, полноценный holdout 30 суток, настоящая оценка 15 задач команды и достижение целей ТЗ ещё не подтверждены. Локальный демонстрационный цикл не выдаёт approved после исправления, поскольку нет подтверждённой контейнерной изоляции и реального LLM; он подтверждает исправление именно детерминированных проверок. Никаких изменений в реальную сеть и удалённый репозиторий не выполнено.

## Автономный Groq-режим
Актуальная пользовательская инструкция — QUICKSTART_RU.md. Запустите START.bat на Windows или python -m network_reviewer --help. Команды benchmark, check-api, live-benchmark, review и events доступны без командного репозитория. Подключение командных зависимостей не требуется. Новый ключ вводится в скрытом приглашении или в локальном .env. В поставке ключей нет. Offline mutation benchmark отделен от реального LLM benchmark.
