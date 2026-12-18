export type Mode = 'demo' | 'live';
export type RiskLevel = 'normal' | 'risk' | 'overload' | 'offline' | 'unknown';
export interface TaskInput {
  use_llm?: boolean;
  prompt: string;
  scenario_id: string;
  horizon_min: number;
}
export interface Task {
  task_id: string;
  status: string;
  agent_statuses: Record<string, string>;
  iteration: number | null;
  error: string | null;
  classification: string;
  created_at: string;
  updated_at: string;
  input?: TaskInput;
  execution_kind?: string;
}
export interface Scenario {
  synthetic_data?: boolean;
  id: string;
  name: string;
  description: string;
}
export interface Station {
  station_id: string;
  x: number | null;
  y: number | null;
  capacity_mbps: number | null;
}
export interface Link {
  source_id: string;
  target_id: string;
  max_transfer_mbps: number | null;
}
export interface Network {
  stations: Station[];
  links: Link[];
}
export interface StationView extends Station {
  load: number | null;
  level: RiskLevel;
  demand: number | null;
}
export interface Forecast {
  station_id: string;
  forecast_at: string;
  horizon_min: number;
  predicted_demand_mbps: number | null;
  predicted_load_pct: number | null;
  predicted_volume_mb?: number | null;
  day_offset?: number;
  risk?: boolean;
  model_version?: string;
}
export interface HistoryPoint {
  station_id: string;
  timestamp: string;
  load_pct: number | null;
  volume_mb?: number | null;
  slot?: number;
}
export type Data = Record<string, unknown>;
export interface TaskResult {
  network?: Network | null;
  execution_kind?: string;
  provenance?: Data | null;
  analysis?: Data | null;
  diff?: string | null;
  forecast: Forecast[];
  simulation?: Data | null;
  review?: Data | null;
  metrics: Data;
  history?: HistoryPoint[];
}
export interface TaskClient {
  retryAgent?: (id: string, role: string) => Promise<Task>;
  mode: Mode;
  getTask(id: string, signal?: AbortSignal): Promise<Task>;
  getResult(id: string, signal?: AbortSignal): Promise<TaskResult>;
  createTask(input: TaskInput, signal?: AbortSignal): Promise<Task>;
  getScenarios(signal?: AbortSignal): Promise<Scenario[]>;
  getNetwork(scenario: string, signal?: AbortSignal): Promise<Network>;
  health(signal?: AbortSignal): Promise<boolean>;
}

export const statuses: Record<string, string> = {
  created: 'В очереди',
  fetching_repository: 'Подготовка контекста',
  analyzing: 'Анализ данных',
  developing: 'Подготовка решения',
  testing: 'Проверка в симуляторе',
  reviewing: 'Проверка результата',
  revision: 'Исправление замечаний',
  completed: 'Завершена',
  completed_with_warnings: 'С предупреждениями',
  failed: 'Ошибка',
};
export const terminal = (status: string) =>
  ['completed', 'completed_with_warnings', 'failed'].includes(status);
export const statusLabel = (status: string) => statuses[status] || status;
export const object = (value: unknown): Data =>
  value && typeof value === 'object' && !Array.isArray(value) ? (value as Data) : {};
export const rows = (value: unknown): Data[] =>
  Array.isArray(value) ? value.filter((v) => v && typeof v === 'object' && !Array.isArray(v)) : [];
export const strings = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : [];
export function numberValue(value: unknown): number | null {
  if (typeof value !== 'number' && (typeof value !== 'string' || value.trim() === '')) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}
export function formatNumber(value: unknown, digits = 0): string {
  const number = numberValue(value);
  return number === null
    ? '—'
    : new Intl.NumberFormat('ru-RU', { maximumFractionDigits: digits }).format(number);
}
export function riskLevel(load: number | null, available = true): RiskLevel {
  if (!available) return 'offline';
  if (load === null) return 'unknown';
  return load > 100 ? 'overload' : load > 85 ? 'risk' : 'normal';
}
export const riskLabels: Record<RiskLevel, string> = {
  normal: 'Норма',
  risk: 'Риск',
  overload: 'Перегрузка',
  offline: 'Недоступна',
  unknown: 'Нет данных',
};
export function reduction(before: unknown, after: unknown): number | null {
  const a = numberValue(before),
    b = numberValue(after);
  return a === null || b === null || a <= 0 ? null : ((a - b) / a) * 100;
}
export function normalizeNetwork(value: unknown): Network {
  const data = object(value);
  const stations = rows(data.stations)
    .filter((s) => typeof s.station_id === 'string')
    .map((s) => ({
      station_id: String(s.station_id),
      x: numberValue(s.x),
      y: numberValue(s.y),
      capacity_mbps: numberValue(s.capacity_mbps),
    }));
  const ids = new Set(stations.map((s) => s.station_id));
  const links = rows(data.links)
    .filter((l) => ids.has(String(l.source_id)) && ids.has(String(l.target_id)))
    .map((l) => ({
      source_id: String(l.source_id),
      target_id: String(l.target_id),
      max_transfer_mbps: numberValue(l.max_transfer_mbps),
    }));
  return { stations, links };
}
export function networkStations(
  stations: Station[],
  result: TaskResult | null,
  view: 'before' | 'after',
  horizon: number | null,
): StationView[] {
  const states = rows(result?.simulation?.[view]);
  return stations.map((station) => {
    const state = states
      .filter((s) => s.station_id === station.station_id)
      .sort((a, b) => String(b.timestamp).localeCompare(String(a.timestamp)))[0];
    const forecast = result?.forecast
      .filter(
        (f) =>
          f.station_id === station.station_id && (horizon === null || f.horizon_min === horizon),
      )
      .sort(
        (a, b) => b.forecast_at.localeCompare(a.forecast_at) || b.horizon_min - a.horizon_min,
      )[0];
    const available =
      station.capacity_mbps !== 0 &&
      numberValue(state?.capacity_mbps) !== 0 &&
      state?.available !== false &&
      state?.available !== 'false';
    const load = !available
      ? null
      : state
        ? numberValue(state.load_pct)
        : view === 'before'
          ? numberValue(forecast?.predicted_load_pct)
          : null;
    return {
      ...station,
      capacity_mbps: !available ? 0 : (numberValue(state?.capacity_mbps) ?? station.capacity_mbps),
      load,
      level: riskLevel(load, available),
      demand: numberValue(
        state?.demand_mbps ?? (view === 'before' ? forecast?.predicted_demand_mbps : null),
      ),
    };
  });
}
export function normalizeResult(value: unknown): TaskResult {
  const data = object(value);
  const source = object(data.provenance).source;
  const city = source === 'traceset.zip';
  const validTime = (s: string) => source === 'Performance_4G_Weekday.csv'
    ? /^(?:[01]\d|2[0-3]):(?:00|30)$/.test(s) : Number.isFinite(Date.parse(s));
  const forecast = rows(data.forecast)
    .filter(
      (f) =>
        typeof f.station_id === 'string' &&
        typeof f.forecast_at === 'string' &&
        validTime(f.forecast_at) &&
        [15, 30, 60].includes(numberValue(f.horizon_min) ?? 0),
    )
    .map((f) => ({
      station_id: String(f.station_id),
      forecast_at: String(f.forecast_at),
      horizon_min: Number(f.horizon_min),
      predicted_demand_mbps: numberValue(f.predicted_demand_mbps),
      predicted_load_pct: numberValue(f.predicted_load_pct),
      ...(city ? { predicted_volume_mb: numberValue(f.predicted_volume_mb) } : {}),
      ...(f.day_offset === 1 ? { day_offset: 1 } : {}),
      risk: typeof f.risk === 'boolean' ? f.risk : undefined,
      model_version: typeof f.model_version === 'string' ? f.model_version : undefined,
    }));
  const history = Array.isArray(data.history)
    ? rows(data.history)
        .filter(
          (point) =>
            typeof point.station_id === 'string' &&
            point.station_id.trim() !== '' &&
            typeof point.timestamp === 'string' &&
            validTime(point.timestamp) &&
            numberValue(city ? point.volume_mb : point.load_pct) !== null &&
            numberValue(city ? point.volume_mb : point.load_pct)! >= 0,
        )
        .map((point) => ({
          station_id: String(point.station_id),
          timestamp: String(point.timestamp),
          load_pct: numberValue(point.load_pct),
          ...(city ? { volume_mb: numberValue(point.volume_mb) } : {}),
          ...(typeof point.slot === 'number' ? { slot: point.slot } : {}),
        }))
    : undefined;
  return {
    execution_kind: typeof data.execution_kind === 'string' ? data.execution_kind : undefined,
    provenance: data.provenance ? object(data.provenance) : null,
    network: data.network ? normalizeNetwork(data.network) : null,
    history,
    analysis: data.analysis ? object(data.analysis) : null,
    diff: typeof data.diff === 'string' ? data.diff : null,
    forecast,
    simulation: data.simulation ? object(data.simulation) : null,
    review: data.review ? object(data.review) : null,
    metrics: object(data.metrics),
  };
}
export function taskFromJson(value: unknown): Task {
  const data = object(value);
  if (typeof data.task_id !== 'string' || typeof data.status !== 'string')
    throw new Error('Backend вернул некорректный формат задачи');
  const iteration = numberValue(data.iteration);
  const agents = Object.fromEntries(
    Object.entries(object(data.agent_statuses)).filter(
      (entry): entry is [string, string] => typeof entry[1] === 'string',
    ),
  );
  return {
    task_id: data.task_id,
    execution_kind: typeof data.execution_kind === 'string' ? data.execution_kind : undefined,
    input:
      typeof object(data.input).prompt === 'string' &&
      typeof object(data.input).scenario_id === 'string' &&
      [15, 30, 60].includes(Number(object(data.input).horizon_min))
        ? {
            prompt: String(object(data.input).prompt),
            scenario_id: String(object(data.input).scenario_id),
            horizon_min: Number(object(data.input).horizon_min),
            ...(object(data.input).use_llm === true ? { use_llm: true } : {}),
          }
        : undefined,
    status: data.status,
    agent_statuses: agents,
    iteration:
      iteration !== null && Number.isInteger(iteration) && iteration >= 0 && iteration <= 2
        ? iteration
        : null,
    error: typeof data.error === 'string' ? data.error : null,
    classification: typeof data.classification === 'string' ? data.classification : 'unknown',
    created_at: typeof data.created_at === 'string' ? data.created_at : '',
    updated_at: typeof data.updated_at === 'string' ? data.updated_at : '',
  };
}
export function taskHref(mode: Mode, id: string, page = 'overview') {
  return `#/${mode}/tasks/${encodeURIComponent(id)}/${page}`;
}

export function sourceLabel(result: TaskResult | null, mode: Mode) {
  if (result?.provenance?.semi_synthetic) return 'Реальные измерения · полусинтетическая симуляция';
  if (mode === 'demo' || result?.provenance?.synthetic_data === true) return 'Синтетические данные';
  if (result?.provenance?.synthetic_data === false) return 'Реальные измерения';
  return 'Источник данных не подтверждён';
}

export function observationTime(value: string, unspecified: boolean) {
  return Date.parse(unspecified && !/(Z|[+-]\d{2}:\d{2})$/i.test(value) ? `${value}Z` : value);
}
