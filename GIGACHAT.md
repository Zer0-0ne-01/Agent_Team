# GigaChat Сбера в Agent_Team

Выполняйте команды в одном окне PowerShell. Для перезапуска сайта остановите предыдущий процесс сочетанием Ctrl+C в его окне. Работающий процесс не получит новые переменные.

## Настройка

Если ключ уже задан в этом окне, ввод не потребуется. Используйте ключ авторизации без префикса Basic. Не вставляйте его в текст задачи или командную строку.

```powershell
Set-Location "$HOME\AgentSite\Agent_Team"
$env:AGENT_TEAM_EXECUTION_MODE = 'csv'
$env:GIGACHAT_BASE_URL = 'https://api.giga.chat/v1'
$env:GIGACHAT_MODEL = 'GigaChat-2'
if (-not $env:GIGACHAT_SCOPE) { $env:GIGACHAT_SCOPE = 'GIGACHAT_API_PERS' }
if (-not $env:GIGACHAT_CREDENTIALS) {
    $secret = Read-Host 'Ключ авторизации GigaChat' -AsSecureString
    try { $env:GIGACHAT_CREDENTIALS = [System.Net.NetworkCredential]::new('', $secret).Password }
    finally { $secret.Dispose() }
}
$env:GIGACHAT_MODEL = 'GigaChat'
$env:GIGACHAT_ANALYST_MODEL = $env:GIGACHAT_MODEL
$env:GIGACHAT_DATA_ENGINEER_MODEL = $env:GIGACHAT_MODEL
$env:GIGACHAT_ML_ENGINEER_MODEL = $env:GIGACHAT_MODEL
```

Укажите scope и доступные модели из проверенной конфигурации. Общая модель применяется при отсутствии переопределения для роли. SDK получает и обновляет OAuth-токен. Не задавайте GIGACHAT_ACCESS_TOKEN. Если цепочка сертификатов уже доверена Windows, дополнительных действий не требуется. Для отдельного проверенного файла доверенных CA в PEM задайте путь вне Git.

```powershell
$env:GIGACHAT_CA_BUNDLE_FILE = (Resolve-Path -LiteralPath (Read-Host 'Путь к доверенному PEM')).Path
```

## Реальные проверки с расходом токенов

Запускайте только после решения использовать API. Если зависимости ещё не установлены, сначала запустите python start_site.py --install и остановите сервер после установки.

```powershell
.\.venv\Scripts\python.exe -m tools.sber_check smoke
if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\python.exe -m tools.sber_check stress }
```

Первый тест делает один короткий запрос без повторов. Второй через FastAPI TestClient запускает одну задачу LTE Stress на 15 минут во временной базе с настоящим SDK и измерениями из real_data. У каждой роли до двух попыток при временных ошибках. Ненулевой код завершения означает ошибку. Требуется завершение всех трёх ролей, Runner и Reviewer. Статус completed_with_warnings ожидаем из-за модельных допущений.

## Сайт

```powershell
.\.venv\Scripts\python.exe .\start_site.py
```

Откройте http://127.0.0.1:5173/ в режиме Backend. Флажок «Подключить ИИ-агентов» разрешает отправку первых 500 символов задачи, сценария, горизонта, сводки и предыдущей рекомендации. Повторный запуск из интерфейса снова расходует токены. После остановки сервера можно очистить ключ текущего окна.

```powershell
Remove-Item Env:GIGACHAT_CREDENTIALS -ErrorAction SilentlyContinue
```

Без AGENT_TEAM_LLM_PROVIDER для совместимости выбран openrouter. Для переключения явно задайте openrouter или gigachat и перезапустите сайт. Автоматического перехода нет. Повтор роли задачи другого провайдера блокируется. Для OpenRouter нужны OPENROUTER_API_KEY и OPENROUTER_BASE_URL=https://openrouter.ai/api/v1.

Reviewer локально проверяет подтверждённые источники, прогноз, ошибки на тестовых парах и допустимость модельных переносов. Внешнего аудита нет, поэтому independent=false. Синтетические CSV и неподтверждённые LTE сохраняют внутренние проверки. Для измерений без топологии Runner пропущен.

Офлайн-тесты запускайте в чистом окне без ключей и переменных провайдера.
