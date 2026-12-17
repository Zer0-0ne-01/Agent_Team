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
import { createDemoClient, demoTasks, demoHistory } from './demo';
import { readHistory, saveTask } from './storage';
import { useTask } from './useTask';
import { useTaskHistory } from './useTaskHistory';
import { statusLabel, taskHref, sourceLabel } from './domain';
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
function publicDemoEnabled() {
  return import.meta.env.MODE === 'public-demo' || import.meta.env.VITE_DEMO_ONLY === 'true';
}
function readRoute(): Route {
  const parts = window.location.hash.replace(/^#\/?/, '').split('/'),
    mode = parts[0] === 'demo' ? 'demo' : parts[0] === 'live' ? 'live' : null;
  if (publicDemoEnabled() && (mode !== 'demo' || parts[1] !== 'tasks'))
    return { mode: 'demo', page: 'overview', id: demoTasks[0].task_id };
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
  const updated = { ...previous, ...task, input: task.input ?? previous?.input };
  return previous
    ? tasks.map((item) => (item.task_id === task.task_id ? updated : item))
    : [updated, ...tasks].slice(0, 100);
}
function initialHistory() {
  const stored = readHistory('demo');
  return {
    demo: demoHistory(stored),
    live: readHistory('live'),
  };
}
export default function App() {
  const demoOnly = publicDemoEnabled();
  const [route, setRoute] = useState(readRoute),
    [history, setHistory] = useState(initialHistory),
    [formOpen, setFormOpen] = useState(false),
    [menuOpen, setMenuOpen] = useState(false);
  useEffect(() => {
    if (demoOnly && !window.location.hash.startsWith('#/demo/'))
      window.history.replaceState(null, '', taskHref('demo', demoTasks[0].task_id));
  }, [demoOnly, route]);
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
  const menuButton = useRef<HTMLButtonElement>(null);
  const navigation = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!menuOpen || formOpen) return;
    const previous = menuButton.current;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const focusable = () =>
      Array.from(
        navigation.current?.querySelectorAll<HTMLElement>('a[href],button:not([disabled])') || [],
      );
    focusable()[0]?.focus();
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        setMenuOpen(false);
      }
      if (event.key !== 'Tab') return;
      const elements = focusable(),
        first = elements[0],
        last = elements[elements.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      }
      if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    };
    window.addEventListener('keydown', keyboard);
    return () => {
      window.removeEventListener('keydown', keyboard);
      document.body.style.overflow = overflow;
      previous?.focus();
    };
  }, [menuOpen, formOpen]);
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
  const updateHistory = useCallback(
    (next: Task) => {
      if (mode) remember(mode, next);
    },
    [mode, remember],
  );
  const historyStatus = useTaskHistory(
    client,
    tasks,
    mode !== null && route.page === 'tasks',
    updateHistory,
  );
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
    const latest = next === 'demo' ? demoTasks[0] : history[next][0];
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
              Выберите данные сети, рассчитайте прогноз нагрузки и сравните результат
              перераспределения спроса.
            </p>
            <div className="welcome-actions">
              <button className="button secondary" onClick={() => switchMode('demo')}>
                Посмотреть демо <ArrowRight size={17} />
              </button>
              <button className="button primary" onClick={() => switchMode('live')}>
                Работать с данными <ArrowUpRight size={17} />
              </button>
            </div>
            <p className="welcome-note">
              <ShieldCheck size={14} />
              Исторические данные и сценарии. Без управления реальной сетью.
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
        <aside
          ref={navigation}
          id="workspace-navigation"
          className={`sidebar ${menuOpen ? 'is-open' : ''}`}
          role={menuOpen ? 'dialog' : undefined}
          aria-modal={menuOpen || undefined}
          aria-label={menuOpen ? 'Навигация' : undefined}
        >
          {menuOpen && (
            <button
              className="icon-button sidebar-close"
              aria-label="Закрыть меню"
              onClick={() => setMenuOpen(false)}
            >
              <X size={18} />
            </button>
          )}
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
              {!demoOnly && (
                <button
                  aria-pressed={mode === 'live'}
                  className={mode === 'live' ? 'active' : ''}
                  onClick={() => switchMode('live')}
                >
                  Backend
                </button>
              )}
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
          </div>
        </aside>
        <div className="workspace" inert={menuOpen || undefined}>
          <header className="topbar">
            <div>
              <button
                className="icon-button mobile-menu"
                ref={menuButton}
                aria-controls="workspace-navigation"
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
                {sourceLabel(snapshot.result, mode)}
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
                status={historyStatus}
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
