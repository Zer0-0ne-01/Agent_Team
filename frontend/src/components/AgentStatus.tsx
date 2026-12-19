import { Activity, Check, Code2, Database, LoaderCircle } from 'lucide-react';
import { useState } from 'react';
import { object, rows, terminal, type Task, type TaskClient, type Data } from '../domain';
const agents = [
  {
    key: 'analyst',
    name: 'Data Analyst',
    role: 'Анализ данных и поиск рисков',
    color: 'orange',
    Icon: Activity,
  },
  {
    key: 'data_engineer',
    name: 'Data Engineer',
    role: 'Подготовка данных и признаков',
    color: 'cyan',
    Icon: Database,
  },
  {
    key: 'ml_engineer',
    name: 'ML Engineer',
    role: 'Модель и прогноз нагрузки',
    color: 'violet',
    Icon: Code2,
  },
];
const labels: Record<string, string> = {
  pending: 'Ожидает запуска',
  running: 'Работает',
  completed: 'Завершил работу',
  failed: 'Ошибка',
  idle: 'Ожидает запуска',
  skipped: 'Не запускался',
};
interface Props {
  task: Task | null;
  analysis?: Data | null;
  retry?: TaskClient['retryAgent'];
  onRefresh?: () => void;
}

export function AgentStatus({ task, analysis, retry, onRefresh }: Props) {
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState({ key: '', text: '' });
  async function repeat(key: string) {
    if (!task || !retry || busy) return;
    setBusy(key);
    setMessage({ key, text: 'Отправляем запрос…' });
    try {
      await retry(task.task_id, key);
      setMessage({ key, text: 'Запрос принят' });
      onRefresh?.();
    } catch (error) {
      setMessage({ key, text: error instanceof Error ? error.message : 'Не удалось повторить' });
    } finally {
      setBusy('');
    }
  }
  const llm = task?.input?.use_llm;
  const computed = task?.execution_kind === 'csv' && !llm;
  const names: Record<string, string> = {
    analyst: 'Анализ CSV',
    data_engineer: 'Подготовка данных',
    ml_engineer: 'Прогноз нагрузки',
  };
  const roles: Record<string, string> = {
    analyst: 'Статистика выбранного среза',
    data_engineer: 'Чтение и проверка источника',
    ml_engineer: 'Расчёт и оценка прогноза',
  };
  return (
    <section className="agents" aria-label={computed ? 'Этапы расчёта' : 'Команда агентов'}>
      {agents.map(({ key, name, role, color, Icon }, i) => {
        const status = task?.agent_statuses[llm ? `llm_${key}` : key] || 'pending';
        const attempts = rows(analysis?.llm_attempts).filter((a) => a.role === name);
        const diagnostic = object(object(analysis?.llm_diagnostics)[key]);
        const problem = object(analysis?.llm_errors)[key];
        const lines = attempts.map((a) =>
          [
            ['Запрос', a.model],
            ['Фактически', a.actual_model],
            ['Поставщик', a.provider],
            ['HTTP', a.http],
            ['Время, мс', a.elapsed_ms],
            ['Завершение', a.finish_reason],
            ['Бюджет', a.max_tokens],
            ['Вход', a.prompt_tokens],
            ['Выход', a.completion_tokens],
            ['Рассуждения, токенов', a.reasoning_tokens],
            ['Всего', a.total_tokens],
            ['JSON', a.json],
            ['Результат', a.outcome],
            ['Лимит', a.limit],
            ['Retry-After, с', a.retry_after],
            ['Маршрут', a.fallback ? 'Резервный' : a.attempt === 2 ? 'Повтор' : 'Основной'],
          ].map(([k, v]) => [String(k), String(v ?? '—')]),
        );
        async function copy() {
          try {
            await navigator.clipboard.writeText(
              JSON.stringify(
                {
                  role: name,
                  status,
                  error: problem,
                  attempts: lines.map((a) => Object.fromEntries(a)),
                },
                null,
                2,
              ),
            );
            setMessage({ key, text: 'Диагностика скопирована' });
          } catch {
            setMessage({ key, text: 'Нет доступа к буферу обмена' });
          }
        }
        return (
          <article
            className={`agent-card ${color} ${status === 'running' ? 'is-running' : ''}`}
            key={key}
          >
            <div className="agent-art">
              <div className="agent-glow" />
              <Icon className="agent-symbol" size={26} strokeWidth={1.6} />
              <span className="agent-index">0{i + 1}</span>
              <span className={`agent-check ${status}`} aria-label={labels[status] || status}>
                {status === 'completed' ? (
                  <Check size={17} />
                ) : status === 'running' ? (
                  <LoaderCircle className="spin" size={17} />
                ) : (
                  <span className="small-dot" />
                )}
              </span>
              <div className="art-lines" />
            </div>
            <div className="agent-content">
              <h3>{computed ? names[key] : name}</h3>
              <p>{llm ? String(diagnostic.provider ?? "ИИ") + " · рекомендации" : computed ? roles[key] : role}</p>
              <div className={`agent-state ${status}`}>
                <span className="small-dot" />
                {labels[status] || status}
              </div>
              {llm && (
                <details className="agent-diagnostics">
                  <summary>Диагностика · вызовы ({attempts.length})</summary>
                  {diagnostic.model != null && <p>{String(diagnostic.model)} · {String(diagnostic.attempts)} попыток · {String(diagnostic.elapsed_ms)} мс</p>}
                  {typeof problem === 'string' && <p>Причина · {problem}</p>}
                  {!lines.length && <p>Нет записанных вызовов</p>}
                  {lines.map((entries, index) => (
                    <dl key={index}>
                      {entries.map(([field, value]) => (
                        <div key={field}>
                          <dt>{field}</dt>
                          <dd>{value}</dd>
                        </div>
                      ))}
                    </dl>
                  ))}
                  <button className="text-button" type="button" onClick={copy}>
                    Копировать диагностику
                  </button>
                  {retry && task && (
                    <button
                      className="text-button"
                      type="button"
                      disabled={!!busy || !terminal(task.status)}
                      onClick={() => repeat(key)}
                    >
                      Повторить агента
                    </button>
                  )}
                  {message.key === key && <div role="status">{message.text}</div>}
                </details>
              )}
            </div>
          </article>
        );
      })}
    </section>
  );
}
