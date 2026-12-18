import { useEffect, useState } from 'react';
import {
  ArrowDownRight,
  ArrowUpRight,
  Check,
  ChevronRight,
  CircleAlert,
  Clock3,
  Copy,
  ListChecks,
  LoaderCircle,
  Plus,
  Radio,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react';
import { DataProvenance } from './DataProvenance';
import { AgentStatus } from './AgentStatus';
import { MeasuredChart } from './MeasuredChart';
import { NetworkMap } from './NetworkMap';
import { ForecastChart } from './ForecastChart';
import { OptimizationResult } from './OptimizationResult';
import {
  formatNumber,
  networkStations,
  normalizeNetwork,
  object,
  reduction,
  rows,
  statusLabel,
  taskHref,
  terminal,
  sourceLabel,
} from '../domain';
import type { Mode, Network, Scenario, Task, TaskClient, TaskResult } from '../domain';
interface Props {
  task: Task | null;
  result: TaskResult | null;
  client: TaskClient;
  scenarios: Scenario[];
  mode: Mode;
  loading: boolean;
  error: string | null;
  updatedAt: number | null;
  onRefresh: () => void;
  onCreate: () => void;
  canCreate: boolean;
}
const stages = [
  ['created', 'Задача'],
  ['analyzing', 'Анализ'],
  ['developing', 'Разработка'],
  ['testing', 'Симуляция'],
  ['reviewing', 'Проверка'],
  ['completed', 'Отчёт'],
];
export function Dashboard({
  task,
  result,
  client,
  scenarios,
  mode,
  loading,
  error,
  updatedAt,
  onRefresh,
  onCreate,
  canCreate,
}: Props) {
  const computed = task?.execution_kind === 'csv';
  const real = result?.provenance?.synthetic_data === false || task?.input?.scenario_id.startsWith('lte_');
  const scenario = task?.input?.scenario_id;
  const city = scenario === 'city';
  const external = city || scenario === 'netdata';
  const availableHorizons = [...new Set(result?.forecast.map((point) => point.horizon_min) || [])];
  const horizon =
    task?.input?.horizon_min ?? (availableHorizons.length === 1 ? availableHorizons[0] : null);
  const [selected, setSelected] = useState('BS-03'),
    [view, setView] = useState<'before' | 'after'>('before'),
    [networkAttempt, setNetworkAttempt] = useState(0),
    [copied, setCopied] = useState(false),
    [copyError, setCopyError] = useState(false);
  const networkKey = `${mode}:${task?.task_id}:${scenario}`;
  const [networkState, setNetworkState] = useState<{
    key: string;
    data: Network;
    error: string | null;
    loading: boolean;
  }>({ key: '', data: { stations: [], links: [] }, error: null, loading: false });
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setNetworkState({
      key: networkKey,
      data: { stations: [], links: [] },
      error: null,
      loading: !!scenario,
    });
    if (scenario)
      void client
        .getNetwork(scenario, controller.signal)
        .then((data) => {
          if (active) setNetworkState({ key: networkKey, data, error: null, loading: false });
        })
        .catch((error) => {
          if (active)
            setNetworkState({
              key: networkKey,
              data: { stations: [], links: [] },
              error: error instanceof Error ? error.message : 'Схема недоступна',
              loading: false,
            });
        });
    return () => {
      active = false;
      controller.abort();
    };
  }, [client, scenario, networkKey, networkAttempt]);
  useEffect(() => {
    setView('before');
    setSelected('BS-03');
  }, [networkKey]);
  const network = result?.network?.stations.length
    ? { data: result.network, error: null, loading: false }
    : networkState.key === networkKey
      ? networkState
      : { data: { stations: [], links: [] }, error: null, loading: false };
  const inferred = [
    ...new Map(
      [...(result?.forecast || []), ...rows(result?.simulation?.before)]
        .filter((row) => typeof row.station_id === 'string')
        .map((row) => [String(row.station_id), row]),
    ).values(),
  ];
  const stations = networkStations(
    network.data.stations.length
      ? network.data.stations
      : normalizeNetwork({ stations: inferred }).stations,
    scenario === 'lte_stress' && !result?.simulation ? null : result,
    view === 'after' && !rows(result?.simulation?.after).length ? 'before' : view,
    horizon,
  );
  const stressSource = scenario === 'lte_stress'
    ? rows(result?.simulation?.transfers)[0]?.source_id
    : null;
  const selection = stations.some((s) => s.station_id === selected)
    ? selected
    : typeof stressSource === 'string' ? stressSource : stations[0]?.station_id || '';
  const risk = stations.filter((s) => ['risk', 'overload'].includes(s.level)).length,
    offline = stations.filter((s) => s.level === 'offline').length,
    known = stations.filter((s) => s.load !== null).length,
    unknown = stations.filter((s) => s.level === 'unknown').length;
  const comparison = object(result?.simulation?.comparison),
    improvement = reduction(
      object(comparison.baseline).overloaded_station_minutes,
      object(comparison.optimized).overloaded_station_minutes,
    );
  const stageStates = [
    'completed',
    task?.agent_statuses.analyst,
    task?.agent_statuses.ml_engineer,
    task?.agent_statuses.runner,
    task?.agent_statuses.reviewer,
    task && terminal(task.status) ? (task.status === 'failed' ? 'failed' : 'completed') : 'pending',
  ];
  const cityTotal = result?.forecast.reduce((sum, point) => sum + (point.predicted_volume_mb ?? 0), 0);
  const failed = task?.status === 'failed',
    warnings = task?.status === 'completed_with_warnings';
  const title = !task
    ? 'Прогноз начинается с задачи'
    : failed
      ? 'Задача требует внимания'
      : warnings
        ? 'Расчёт завершён с предупреждениями'
        : terminal(task.status)
          ? computed
            ? 'Расчёт завершён'
            : 'Сеть под контролем'
          : computed
            ? 'Выполняется расчёт'
            : 'Команда работает над задачей';
  async function copyLink() {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      setCopyError(false);
    } catch {
      setCopyError(true);
    }
  }
  return (
    <div className="dashboard">
      <div className="page-heading">
        <div>
          <div className="eyebrow">
            <span className="live-dot" /> NETWORK INTELLIGENCE
          </div>
          <h1>{title}</h1>
          <p>
            {task?.input?.prompt ||
              (task
                ? `Задача ${task.task_id}`
                : 'Выберите сценарий, чтобы найти риски перегрузки заранее.')}
          </p>
        </div>
        <button className="button primary" onClick={onCreate} disabled={!canCreate}>
          <Plus size={17} />
          Создать задачу
        </button>
      </div>
      {mode === 'demo' && (
        <div className="demo-strip">
          <span>
            <i />
            Демонстрация на синтетических данных
          </span>
          <span>Агенты не запускаются</span>
        </div>
      )}
      {error && (
        <div className="notice error-notice" role="alert">
          <CircleAlert size={18} />
          <span>
            <strong>Не удалось обновить задачу.</strong> {error}
            {updatedAt && <small>Показаны данные последнего успешного запроса.</small>}
          </span>
          <button className="text-button" onClick={onRefresh}>
            <RotateCcw size={14} />
            Повторить
          </button>
        </div>
      )}
      {task?.error && (
        <div
          className={`notice ${warnings ? 'network-warning' : 'error-notice'}`}
          role={warnings ? 'status' : 'alert'}
        >
          <CircleAlert size={18} />
          <span>
            <strong>{warnings ? 'Предупреждения расчёта' : 'Ошибка выполнения'}</strong>
            <small>{task.error}</small>
          </span>
          <button className="text-button" onClick={onCreate} disabled={!canCreate}>
            Новый запуск
          </button>
        </div>
      )}
      {loading && !task && (
        <div className="loading-banner" role="status">
          <LoaderCircle className="spin" size={17} />
          Получаем состояние задачи…
        </div>
      )}
      {task && (
        <section className="task-progress panel">
          <div className="task-progress-top">
            <div>
              <span className={`status-pill ${task.status}`}>
                <i />
                {statusLabel(task.status)}
              </span>
              <span className="scenario-name">
                {scenarios.find((s) => s.id === scenario)?.name || 'Сценарий не передан'}
              </span>
              <span className="iteration">
                {task.iteration === null
                  ? 'Исправления: нет данных'
                  : `Исправления: ${task.iteration}/2`}
              </span>
            </div>
            <button
              className="text-button task-id"
              title={task.task_id}
              onClick={() => void copyLink()}
            >
              <Copy size={12} />
              {copied ? 'Ссылка скопирована' : task.task_id.slice(0, 20)}
            </button>
          </div>
          <div className={`stage-track ${failed ? 'has-error' : ''}`}>
            {stages.map(([key, label], index) => (
              <div
                key={key}
                className={stageStates[index] === 'completed' ? 'done' : stageStates[index] === 'running' ? 'current' : stageStates[index]}
              >
                <span>{stageStates[index] === 'completed' ? <Check size={12} /> : stageStates[index] === 'skipped' ? '–' : stageStates[index] === 'failed' ? '!' : index + 1}</span>
                <strong>{label}{stageStates[index] === 'skipped' && ' · пропущено'}</strong>
                {index < stages.length - 1 && <i />}
              </div>
            ))}
          </div>
          {copyError && (
            <p className="panel-note">
              Копирование недоступно. Ссылку можно скопировать из адресной строки.
            </p>
          )}
        </section>
      )}
      <DataProvenance result={result} mode={mode} />
      <section className="kpi-grid" aria-label="Сводка сети">
        <div className="kpi-card">
          <div>
            <span>{city ? 'Станции City' : scenario === 'netdata' ? 'Ячейки NetData' : real ? 'Секторы LTE' : 'Станции в сценарии'}</span>
            <Radio size={17} />
          </div>
          <strong>
            {stations.length || '—'}
            <small>{city ? 'станций' : real ? 'секторов' : 'станций'}</small>
          </strong>
          <p>{city ? 'Относительные координаты' : real ? 'Измерения по секторам' : offline ? `${offline} недоступна` : 'Схема базовых станций'}</p>
        </div>
        <div className="kpi-card">
          <div>
            <span>{city ? 'Прогноз трафика' : scenario === 'lte_stress' ? 'Риск в модели ×2' : 'В зоне риска'}</span>
            <CircleAlert size={17} />
          </div>
          <strong className={risk ? 'text-risk' : ''}>
            {city && result?.forecast.length ? formatNumber(cityTotal, 1) : known ? String(risk) : '—'}
            <small>{city ? 'МБ по выбранным станциям' : known ? `из ${known} с данными` : 'нет данных'}</small>
          </strong>
          <p>
            {city ? 'Неизвестна ёмкость станций' : unknown > 0
              ? `${unknown} без данных о нагрузке`
              : stations.some((s) => s.level === 'overload')
                ? `${stations.filter((s) => s.level === 'overload').length} с перегрузкой >100%`
                : 'Порог предупреждения >85%'}
          </p>
        </div>
        <div className="kpi-card">
          <div>
            <span>Горизонт прогноза</span>
            <Clock3 size={17} />
          </div>
          <strong>
            {horizon === null ? '—' : `+${horizon}`}
            <small>{horizon === null ? 'Не передан' : 'минут'}</small>
          </strong>
          <p>
            {task?.input
              ? 'Выбран при создании задачи'
              : horizon !== null
                ? 'Горизонт из результата'
                : 'Параметр задачи не передан backend'}
          </p>
        </div>
        <div className="kpi-card">
          <div>
            <span>Снижение перегрузки</span>
            <ArrowDownRight size={17} />
          </div>
          <strong className={improvement !== null && improvement > 0 ? 'text-normal' : ''}>
            {formatNumber(improvement, 1)}
            <small>{improvement !== null ? '%' : 'нет расчёта'}</small>
          </strong>
          <p>Станция·минуты в симуляции</p>
        </div>
      </section>
      <div className="section-title">
        <div>
          <h2>{task?.input?.use_llm ? 'ИИ-агенты' : computed ? 'Этапы расчёта' : 'Команда агентов'}</h2>
          <p>От данных — к проверенному решению</p>
        </div>
        <span className="quiet-badge">
          {computed ? 'CSV' : '3 агента'} <ChevronRight size={13} />{' '}
          {external ? 'Прогноз по измерениям' : real ? 'Прогноз LTE' : computed ? 'Прогноз + симуляция' : 'Runner + Reviewer'}
        </span>
      </div>
      <AgentStatus task={task} analysis={result?.analysis} retry={client.retryAgent} onRefresh={onRefresh} />
      <div className="section-title network-section-title">
        <div>
          <h2>Что происходит в сети</h2>
          <p>{scenario === 'lte_stress'
            ? 'График LTE — исходный прогноз в %. На схеме до переноса каждый процентный пункт даёт 2 Мбит/с модельного спроса. После переноса показан его новый баланс.'
            : 'Выберите станцию, чтобы увидеть измерения и прогноз'}</p>
        </div>
        <div className="segmented" aria-label="Состояние сети">
          <button
            className={view === 'before' ? 'active' : ''}
            aria-pressed={view === 'before'}
            onClick={() => setView('before')}
          >
            {real && scenario !== 'lte_stress' ? 'Прогноз' : 'До оптимизации'}
          </button>
          <button
            className={view === 'after' ? 'active' : ''}
            aria-pressed={view === 'after'}
            onClick={() => setView('after')}
            disabled={!rows(result?.simulation?.after).length}
          >
            После
          </button>
        </div>
      </div>
      {network.error && (
        <div className="notice network-warning">
          <CircleAlert size={16} />
          <span>Схема сценария недоступна: {network.error}</span>
          <button className="text-button" onClick={() => setNetworkAttempt((n) => n + 1)}>
            Повторить
          </button>
        </div>
      )}
      {network.loading && (
        <p className="panel-note" role="status">
          Получаем станции сценария…
        </p>
      )}
      {external && !result ? <p role="status">Ожидаем измерения источника…</p> : external && result ? (
        <MeasuredChart result={result} city={city} selected={selection} onSelect={setSelected} />
      ) : <div className="network-grid">
        <NetworkMap
          pending={!!task && !terminal(task.status)}
          stress={scenario === 'lte_stress'}
          real={real}
          stations={stations}
          links={network.data.links}
          selected={selection}
          onSelect={setSelected}
        />
        <ForecastChart
          result={result}
          stationId={selection}
          horizon={horizon}
          stations={stations.map((s) => s.station_id)}
          onSelect={setSelected}
        />
      </div>}
      <div className="bottom-grid">
        <OptimizationResult
          simulation={result?.simulation}
          unavailableReason={
            typeof result?.provenance?.simulation_unavailable_reason === 'string'
              ? result.provenance.simulation_unavailable_reason
              : undefined
          }
        />
        <section className="panel verification-preview">
          <div className="panel-heading">
            <div>
              <div className="eyebrow">
                {computed ? 'ПРОВЕРКИ РАСЧЁТА' : 'НЕЗАВИСИМАЯ ПРОВЕРКА'}
              </div>
              <h2>Доверять. И проверять.</h2>
            </div>
            <ShieldCheck size={21} />
          </div>
          <p>
            {result?.provenance?.synthetic_data === false
              ? scenario === 'lte_stress' ? 'Модельные ёмкости и связи. Статусы локальной проверки указаны ниже.' : 'Проверка измерений и прогноза. Без ёмкостей и топологии перераспределение недоступно.'
              : computed
              ? 'Сервер рассчитывает прогноз и симуляцию, проверяет сохранение спроса и ограничения переносов. Независимый Runner и LLM Reviewer не запускались.'
              : 'Результат проходит симулятор и Quality Gate. Проверки, замечания и изменения кода собраны в отчёте.'}
          </p>
          {['runner', 'reviewer'].map((key) => (
            <div className="verification-row" key={key}>
              <span className="verification-icon">
                {key === 'runner' ? <ListChecks size={17} /> : <ShieldCheck size={17} />}
              </span>
              <div>
                <strong>
                  {key === 'runner' ? (computed ? 'Симулятор' : 'Sandbox Runner') : 'Reviewer'}
                </strong>
                <small>
                  {key === 'runner'
                    ? 'Тесты и ограничения симуляции'
                    : 'Оценка результата и замечания'}
                </small>
              </div>
              <span className={`agent-state ${task?.agent_statuses[key] || 'pending'}`}>
                <i className="small-dot" />
                {(
                  {
                    completed: 'Завершён',
                    running: 'Работает',
                    failed: 'Ошибка',
                    skipped: 'Не запускался',
                  } as Record<string, string>
                )[task?.agent_statuses[key] || ''] || 'Ожидает'}
              </span>
            </div>
          ))}
          {task && (
            <a className="report-link" href={taskHref(mode, task.task_id, 'report')}>
              Открыть полный отчёт <ArrowUpRight size={17} />
            </a>
          )}
        </section>
      </div>
      <footer className="dashboard-footer">
        <span>
          <i className="small-dot" />
          {mode === 'demo' ? 'Demo' : 'Данные backend'} · {sourceLabel(result, mode)} · Модель не
          управляет реальной сетью
        </span>
        <span>
          {updatedAt
            ? `Обновлено ${new Date(updatedAt).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}`
            : 'Ожидаем данные'}
        </span>
      </footer>
    </div>
  );
}
