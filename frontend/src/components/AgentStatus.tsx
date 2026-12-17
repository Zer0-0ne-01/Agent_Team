import { Activity, Check, Code2, Database, LoaderCircle } from 'lucide-react';
import type { Task } from '../domain';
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
export function AgentStatus({ task }: { task: Task | null }) {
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
              <p>{llm ? 'OpenRouter · рекомендации' : computed ? roles[key] : role}</p>
              <div className={`agent-state ${status}`}>
                <span className="small-dot" />
                {labels[status] || status}
              </div>
            </div>
          </article>
        );
      })}
    </section>
  );
}
