import { useState } from 'react';
import {
  ArrowRight,
  ChevronRight,
  CircleAlert,
  ListTodo,
  Plus,
  RotateCcw,
  Search,
} from 'lucide-react';
import { statusLabel, taskHref, terminal } from '../domain';
import type { Mode, Task } from '../domain';
import type { HistoryStatus } from '../useTaskHistory';
const date = (value: string) => {
  const number = Date.parse(value);
  return Number.isFinite(number)
    ? new Intl.DateTimeFormat('ru-RU', {
        day: '2-digit',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit',
      }).format(number)
    : 'Время не передано';
};
export function TaskList({
  tasks,
  status,
  mode,
  onCreate,
  onOpen,
  canCreate,
}: {
  tasks: Task[];
  status: HistoryStatus;
  mode: Mode;
  onCreate: () => void;
  onOpen: (id: string) => void;
  canCreate: boolean;
}) {
  const [query, setQuery] = useState(''),
    [filter, setFilter] = useState('all'),
    [id, setId] = useState('');
  const filtered = tasks.filter(
    (task) =>
      `${task.input?.prompt || ''} ${task.task_id}`
        .toLocaleLowerCase()
        .includes(query.toLocaleLowerCase()) &&
      (filter === 'all' ||
        (filter === 'active' && !terminal(task.status)) ||
        (filter === 'completed' && task.status === 'completed') ||
        (filter === 'failed' && task.status === 'failed') ||
        (filter === 'warnings' && task.status === 'completed_with_warnings')),
  );
  return (
    <div className="task-list-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">РАБОЧЕЕ ПРОСТРАНСТВО</div>
          <h1>Задачи команды</h1>
          <p>Прогнозируйте нагрузку. Проверяйте решения. Сохраняйте результат.</p>
        </div>
        <button className="button primary" onClick={onCreate} disabled={!canCreate}>
          <Plus size={17} />
          Создать задачу
        </button>
      </div>
      <div className="notice history-notice">
        <ListTodo size={17} />
        <span>
          История этого браузера ·{' '}
          {mode === 'demo'
            ? 'Демонстрационные задачи'
            : 'Задачи, созданные или открытые на этом устройстве'}
        </span>
      </div>
      {status.error && (
        <div className="notice error-notice" role="alert">
          <CircleAlert size={17} />
          <span>
            Не удалось обновить статусы. Показаны последние известные данные.
            <small>{status.error}</small>
          </span>
          <button className="text-button" onClick={status.refresh}>
            Повторить
          </button>
        </div>
      )}
      <section className="panel task-table" aria-busy={status.loading}>
        <div className="task-toolbar">
          <button
            className="icon-button"
            aria-label="Обновить статусы"
            title="Обновить статусы"
            onClick={status.refresh}
            disabled={status.loading}
          >
            <RotateCcw size={16} className={status.loading ? 'spin' : undefined} />
          </button>
          <label className="search-box">
            <Search size={16} />
            <input
              aria-label="Поиск задач"
              placeholder="Поиск по задаче или ID"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <select
            aria-label="Фильтр статуса"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="all">Все статусы</option>
            <option value="active">В работе</option>
            <option value="completed">Завершены</option>
            <option value="warnings">С предупреждениями</option>
            <option value="failed">С ошибками</option>
          </select>
        </div>
        <div className="task-table-labels">
          <span>Задача</span>
          <span>Статус</span>
          <span>Создана</span>
          <span />
        </div>
        {filtered.length ? (
          filtered.map((task) => (
            <a key={task.task_id} href={taskHref(mode, task.task_id)} className="task-row">
              <div className="task-title-cell">
                <span className={`task-row-icon ${task.status}`}>
                  <ListTodo size={17} />
                </span>
                <div>
                  <strong>{task.input?.prompt || `Задача ${task.task_id}`}</strong>
                  <small>
                    {task.task_id} {task.input ? `· ${task.input.horizon_min} мин` : ''}
                  </small>
                </div>
              </div>
              <span className={`status-pill ${task.status}`}>
                <i />
                {statusLabel(task.status)}
              </span>
              <span className="task-date">{date(task.created_at)}</span>
              <ChevronRight size={16} />
            </a>
          ))
        ) : (
          <div className="empty-visual">
            <ListTodo size={28} />
            <h3>{query || filter !== 'all' ? 'Ничего не найдено' : 'Задач пока нет'}</h3>
            <p>
              {query || filter !== 'all'
                ? 'Попробуйте другой запрос или статус.'
                : 'Создайте первую задачу или откройте существующую по ID.'}
            </p>
          </div>
        )}
        <div className="table-footer">
          {filtered.length} из {tasks.length} задач · {mode === 'demo' ? 'Demo' : 'Backend'}
          {status.updatedAt
            ? ` · Обновлено ${new Date(status.updatedAt).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}`
            : ''}
        </div>
      </section>
      <form
        className="open-task panel"
        onSubmit={(e) => {
          e.preventDefault();
          if (id.trim()) onOpen(id.trim());
        }}
      >
        <div>
          <h3>Есть ID задачи?</h3>
          <p>
            {mode === 'demo'
              ? 'Доступны встроенные примеры и демозадачи, сохранённые в этом браузере.'
              : 'Откройте задачу по ссылке или идентификатору из backend.'}
          </p>
        </div>
        <div className="open-task-input">
          <input
            aria-label="ID задачи"
            value={id}
            onChange={(e) => setId(e.target.value)}
            placeholder="Вставьте task_id"
            required
            maxLength={200}
          />
          <button className="button secondary" type="submit">
            Открыть <ArrowRight size={15} />
          </button>
        </div>
      </form>
    </div>
  );
}
