import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  ChevronRight,
  CircleAlert,
  FileText,
  Layers,
  LayoutDashboard,
  ListTodo,
  Menu,
  Network,
  Plus,
  Radio,
  RotateCcw,
  ShieldCheck,
  X,
} from 'lucide-react';
import { createApiClient } from './api';
import { createDemoClient, demoTasks } from './demo';
import { readHistory, saveTask } from './storage';
import { useTask } from './useTask';
import { statusLabel, taskHref } from './domain';
import type { Mode, Scenario, Task, TaskInput } from './domain';
import { Dashboard } from './components/Dashboard';
import { TaskList } from './components/TaskList';
import { FinalReport } from './components/FinalReport';
import { TaskForm } from './components/TaskForm';
interface Route {
  mode: Mode | null;
  page: 'overview' | 'tasks' | 'report';
  id: string | null;
}
function readRoute(): Route {
  const parts = window.location.hash.replace(/^#\/?/, '').split('/'),
    mode = parts[0] === 'demo' ? 'demo' : parts[0] === 'live' ? 'live' : null;
  if (!mode) return { mode: null, page: 'overview', id: null };
  try {
    return {
      mode,
      page:
        parts[1] === 'tasks' && !parts[2] ? 'tasks' : parts[3] === 'report' ? 'report' : 'overview',
      id: parts[1] === 'tasks' && parts[2] ? decodeURIComponent(parts[2]) : null,
    };
  } catch {
    return { mode, page: 'tasks', id: null };
  }
}
function mergeTasks(tasks: Task[], task: Task) {
  const previous = tasks.find((t) => t.task_id === task.task_id);
  return [
    { ...previous, ...task, input: task.input ?? previous?.input },
    ...tasks.filter((t) => t.task_id !== task.task_id),
  ].slice(0, 100);
}
function initialHistory() {
  const stored = readHistory('demo');
  return {
    demo: [...stored, ...demoTasks.filter((t) => !stored.some((s) => s.task_id === t.task_id))],
    live: readHistory('live'),
  };
}
export default function App() {
  const [route, setRoute] = useState(readRoute),
    [history, setHistory] = useState(initialHistory),
    [formOpen, setFormOpen] = useState(false),
    [menuOpen, setMenuOpen] = useState(false);
  const [connectionAttempt, setConnectionAttempt] = useState(0),
    [storageError, setStorageError] = useState(false);
  const [connection, setConnection] = useState<{
    mode: Mode | null;
    scenarios: Scenario[];
    error: string | null;
    loading: boolean;
  }>({ mode: null, scenarios: [], error: null, loading: false });
  const historyRef = useRef(history);
  historyRef.current = history;
  const client = useMemo(
    () => (route.mode === 'demo' ? createDemoClient(historyRef.current.demo) : createApiClient()),
    [route.mode],
  );
  const snapshot = useTask(client, route.id),
    mode = route.mode;
  const createController = useRef<AbortController | null>(null);
  useEffect(() => () => createController.current?.abort(), []);
  useEffect(() => {
    const listener = () => {
      createController.current?.abort();
      setFormOpen(false);
      setRoute(readRoute());
      setMenuOpen(false);
    };
    window.addEventListener('hashchange', listener);
    return () => window.removeEventListener('hashchange', listener);
  }, []);
  const navigate = useCallback((hash: string) => {
    createController.current?.abort();
    setFormOpen(false);
    window.location.hash = hash;
    setRoute(readRoute());
    setMenuOpen(false);
  }, []);
  const closeForm = useCallback(() => setFormOpen(false), []);
  const remember = useCallback((source: Mode, task: Task) => {
    const saved = saveTask(source, task);
    setStorageError(!saved);
    setHistory((previous) => ({ ...previous, [source]: mergeTasks(previous[source], task) }));
  }, []);
  useEffect(() => {
    if (mode && snapshot.task) remember(mode, snapshot.task);
  }, [mode, snapshot.task, remember]);
  useEffect(() => {
    if (!mode) return;
    const controller = new AbortController();
    let active = true;
    setConnection({ mode, scenarios: [], error: null, loading: true });
    void Promise.all([client.getScenarios(controller.signal), client.health(controller.signal)])
      .then(([scenarios, healthy]) => {
        if (active)
          setConnection({
            mode,
            scenarios: healthy ? scenarios : [],
            error: healthy ? null : 'Backend не подтвердил готовность',
            loading: false,
          });
      })
      .catch((error) => {
        if (active)
          setConnection({
            mode,
            scenarios: [],
            error: error instanceof Error ? error.message : 'Нет связи с backend',
            loading: false,
          });
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [mode, client, connectionAttempt]);
  const scenarios = connection.mode === mode ? connection.scenarios : [],
    tasks = mode ? history[mode] : [];
  const entry = tasks.find((t) => t.task_id === route.id),
    task = snapshot.task ? { ...snapshot.task, input: snapshot.task.input ?? entry?.input } : null;
  const canCreate = scenarios.length > 0;
  async function createTask(input: TaskInput) {
    if (!mode) return;
    const controller = new AbortController();
    createController.current = controller;
    const sourceRoute = window.location.hash;
    const created = await client.createTask(input, controller.signal);
    if (controller.signal.aborted || window.location.hash !== sourceRoute) return;
    remember(mode, { ...created, input });
    setFormOpen(false);
    navigate(taskHref(mode, created.task_id));
  }
  function switchMode(next: Mode) {
    const latest = history[next][0];
    navigate(latest ? taskHref(next, latest.task_id) : `#/${next}/overview`);
  }
  if (!mode)
    return (
      <div className="welcome-page">
        <header className="welcome-header">
          <span className="brand">
            <Layers size={31} />
            <span>
              agent<span className="brand-light">team</span>
              <small>NETWORK INTELLIGENCE</small>
            </span>
          </span>
          <span className="quiet-badge">
            <Radio size={13} />
            Рабочее пространство сетевого инженера
          </span>
        </header>
        <main className="welcome-main">
          <div className="welcome-content">
            <div className="eyebrow">
              <i className="live-dot" /> ПРЕДВИДЕТЬ. ПРОВЕРИТЬ. ПРЕДОТВРАТИТЬ.
            </div>
            <h1>
              Нагрузка растёт.
              <br />
              <span>Сеть под контролем.</span>
            </h1>
            <p>
              Команда из трёх агентов анализирует станции, прогнозирует перегрузки и готовит
              проверенные рекомендации.
            </p>
            <div className="welcome-actions">
              <button className="button primary" onClick={() => switchMode('demo')}>
                Посмотреть демо <ArrowRight size={17} />
              </button>
              <button className="button secondary" onClick={() => switchMode('live')}>
                Подключить backend <ArrowUpRight size={17} />
              </button>
            </div>
            <p className="welcome-note">
              <ShieldCheck size={14} />
              Синтетические сценарии. Без управления реальной сетью.
            </p>
          </div>
          <div className="welcome-art" aria-hidden="true">
            <div className="orb one" />
            <div className="orb two" />
            <div className="orb three" />
            <div className="orb-grid" />
            <span className="welcome-node n1">
              <Activity size={24} />
            </span>
            <span className="welcome-node n2">
              <Network size={25} />
            </span>
            <span className="welcome-node n3">
              <ShieldCheck size={25} />
            </span>
            <div className="orb-caption">
              <span>ANALYZE</span>
              <span>BUILD</span>
              <span>VERIFY</span>
            </div>
          </div>
        </main>
        <footer className="welcome-footer">
          <span>Agent Team / Network Dashboard</span>
          <span>Прогноз → Симуляция → Проверенное решение</span>
        </footer>
      </div>
    );
  const overviewHref = route.id ? taskHref(mode, route.id) : `#/${mode}/overview`,
    reportHref = route.id ? taskHref(mode, route.id, 'report') : null;
  return (
    <>
      <a
        href="#main"
        className="skip-link"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById('main')?.focus();
        }}
      >
        Перейти к содержимому
      </a>
      <div className="app-shell" inert={formOpen || undefined}>
        {menuOpen && (
          <button
            className="sidebar-backdrop"
            aria-label="Закрыть навигацию"
            onClick={() => setMenuOpen(false)}
          />
        )}
        <aside className={`sidebar ${menuOpen ? 'is-open' : ''}`}>
          <a className="brand" href={overviewHref}>
            <Layers size={30} />
            <span>
              agent<span className="brand-light">team</span>
              <small>NETWORK INTELLIGENCE</small>
            </span>
          </a>
          <button
            className="button new-task"
            onClick={() => setFormOpen(true)}
            disabled={!canCreate}
          >
            <Plus size={19} />
            Новая задача
          </button>
          <div className="nav-label">РАБОЧЕЕ ПРОСТРАНСТВО</div>
          <nav aria-label="Основная навигация">
            <a
              href={overviewHref}
              className={route.page === 'overview' ? 'active' : ''}
              aria-label="Обзор сети"
            >
              <LayoutDashboard size={17} />
              Обзор сети
            </a>
            <a
              href={`#/${mode}/tasks`}
              className={route.page === 'tasks' ? 'active' : ''}
              aria-label="Задачи"
            >
              <ListTodo size={17} />
              Задачи
              <span className="nav-count" aria-hidden="true">
                {tasks.length}
              </span>
            </a>
            {reportHref ? (
              <a
                href={reportHref}
                className={route.page === 'report' ? 'active' : ''}
                aria-label="Отчёт"
              >
                <FileText size={17} />
                Отчёт
              </a>
            ) : (
              <span className="nav-disabled" title="Сначала откройте задачу">
                <FileText size={17} />
                Отчёт
              </span>
            )}
          </nav>
          <div className="sidebar-project">
            <div className="nav-label">СЕТЕВОЙ СТЕНД</div>
            <div className="project-card">
              <span className="project-icon">
                <Network size={19} />
              </span>
              <div>
                <strong>Базовые станции</strong>
                <small>Учебная модель сети</small>
              </div>
              <ChevronRight size={14} />
            </div>
          </div>
          {!!tasks.length && (
            <div className="recent-tasks">
              <div className="nav-label">ПОСЛЕДНИЕ ЗАДАЧИ</div>
              {tasks.slice(0, 3).map((recent) => (
                <a
                  href={taskHref(mode, recent.task_id)}
                  key={recent.task_id}
                  className={recent.task_id === route.id ? 'selected' : ''}
                >
                  <span className={`recent-dot ${recent.status}`} />
                  <span>{recent.input?.prompt || recent.task_id}</span>
                  <small>{statusLabel(recent.status)}</small>
                </a>
              ))}
            </div>
          )}
          <div className="sidebar-bottom">
            <div className="mode-switch">
              <button
                aria-pressed={mode === 'demo'}
                className={mode === 'demo' ? 'active' : ''}
                onClick={() => switchMode('demo')}
              >
                Demo
              </button>
              <button
                aria-pressed={mode === 'live'}
                className={mode === 'live' ? 'active' : ''}
                onClick={() => switchMode('live')}
              >
                Backend
              </button>
            </div>
            <div className="sidebar-source">
              <i className={`small-dot ${connection.error ? 'disconnected' : ''}`} />
              <span>
                {mode === 'demo'
                  ? 'Демонстрационные данные'
                  : connection.loading
                    ? 'Подключение…'
                    : connection.error
                      ? 'Backend недоступен'
                      : 'Соединение с API'}
              </span>
            </div>
            <div className="sidebar-profile">
              <span>АВ</span>
              <div>
                <strong>Сетевой инженер</strong>
                <small>Agent Team</small>
              </div>
              <Radio size={17} />
            </div>
          </div>
        </aside>
        <div className="workspace">
          <header className="topbar">
            <div>
              <button
                className="icon-button mobile-menu"
                onClick={() => setMenuOpen(!menuOpen)}
                aria-label={menuOpen ? 'Свернуть меню' : 'Открыть меню'}
                aria-expanded={menuOpen}
              >
                {menuOpen ? <X size={20} /> : <Menu size={20} />}
              </button>
              <span className="topbar-project">Сетевой стенд</span>
              <ChevronRight size={13} />
              <span>
                {route.page === 'tasks'
                  ? 'Задачи'
                  : route.page === 'report'
                    ? 'Отчёт'
                    : 'Обзор сети'}
              </span>
            </div>
            <div>
              <span className={`source-badge ${mode}`}>{mode === 'demo' ? 'DEMO' : 'BACKEND'}</span>
              <span className="synthetic-label">
                <span className="small-dot" />
                Синтетические данные
              </span>
            </div>
          </header>
          <main id="main" className="main-content" tabIndex={-1}>
            {connection.mode === mode && connection.error && (
              <div className="notice error-notice" role="alert">
                <CircleAlert size={18} />
                <span>{connection.error}</span>
                <button
                  className="text-button"
                  onClick={() => setConnectionAttempt((value) => value + 1)}
                >
                  <RotateCcw size={14} />
                  Проверить связь
                </button>
              </div>
            )}
            {storageError && (
              <div className="notice network-warning" role="status">
                Хранилище браузера недоступно. История сохраняется только до перезагрузки страницы.
              </div>
            )}
            {route.page === 'tasks' ? (
              <TaskList
                tasks={tasks}
                mode={mode}
                canCreate={canCreate}
                onCreate={() => setFormOpen(true)}
                onOpen={(id) => navigate(taskHref(mode, id))}
              />
            ) : route.page === 'report' ? (
              <>
                {snapshot.error && (
                  <div className="notice error-notice" role="alert">
                    <span>{snapshot.error}</span>
                    <button className="text-button" onClick={snapshot.refresh}>
                      Повторить запрос
                    </button>
                  </div>
                )}
                {snapshot.loading && <p role="status">Загружаем отчёт…</p>}
                <FinalReport task={task} result={snapshot.result} mode={mode} />
              </>
            ) : (
              <Dashboard
                key={`${mode}:${route.id}`}
                task={task}
                result={snapshot.result}
                client={client}
                scenarios={scenarios}
                mode={mode}
                loading={snapshot.loading}
                error={snapshot.error}
                updatedAt={snapshot.updatedAt}
                onRefresh={snapshot.refresh}
                onCreate={() => setFormOpen(true)}
                canCreate={canCreate}
              />
            )}
          </main>
        </div>
      </div>
      {formOpen && (
        <TaskForm mode={mode} scenarios={scenarios} onClose={closeForm} onCreate={createTask} />
      )}
    </>
  );
}
