import { ApiError } from './api';
import { readHistory } from './storage';
import type { Data, Network, Scenario, Task, TaskClient, TaskInput, TaskResult } from './domain';

export const scenarios: Scenario[] = [
  { id: 'peak', name: 'Час пик', description: 'Рост вечерней нагрузки в деловом районе' },
  { id: 'event', name: 'Массовое мероприятие', description: 'Локальный всплеск спроса у стадиона' },
  { id: 'normal', name: 'Обычная нагрузка', description: 'Штатная работа сети без перегрузок' },
];
const stamp = '2026-12-11T13:00:00Z';
const id = (index: number) => `BS-${String(index + 1).padStart(2, '0')}`;
const coordinates = [
  [12, 38],
  [30, 22],
  [49, 38],
  [68, 18],
  [84, 42],
  [17, 72],
  [39, 67],
  [59, 82],
  [73, 61],
  [91, 78],
];
const edges = [
  [2, 1],
  [2, 4],
  [6, 7],
  [6, 8],
  [5, 0],
  [3, 1],
  [1, 0],
  [7, 9],
  [4, 8],
  [1, 6],
  [2, 3],
  [4, 3],
];
const baseTask = (task_id: string, status: string, input: TaskInput): Task => ({
  task_id,
  status,
  input,
  agent_statuses: {
    analyst: 'completed',
    data_engineer: 'completed',
    ml_engineer: 'completed',
    runner: 'completed',
    reviewer: 'completed',
  },
  iteration: 1,
  error: null,
  classification: 'complex',
  created_at: stamp,
  updated_at: stamp,
});
export const demoTasks: Task[] = [
  baseTask('demo-peak-001', 'completed', {
    prompt: 'Предотвратить перегрузку станций в вечерний час пик',
    scenario_id: 'peak',
    horizon_min: 15,
  }),
  baseTask('demo-event-002', 'completed', {
    prompt: 'Подготовить сеть к массовому мероприятию',
    scenario_id: 'event',
    horizon_min: 30,
  }),
  baseTask('demo-normal-003', 'completed', {
    prompt: 'Оценить обычную нагрузку сети',
    scenario_id: 'normal',
    horizon_min: 15,
  }),
];
const legacyTasks: Record<string, string> = {
  'demo-error-003': 'demo-event-002',
  'demo-reserve-002': 'demo-normal-003',
};
export function demoHistory(stored: Task[]): Task[] {
  const presets = new Map(demoTasks.map((task) => [task.task_id, task]));
  const seen = new Set<string>();
  const history = stored
    .filter((task) => !legacyTasks[task.task_id])
    .map((task) => presets.get(task.task_id) ?? task)
    .filter((task) => {
      if (
        seen.has(task.task_id) ||
        task.status === 'failed' ||
        !task.input ||
        !scenarios.some((s) => s.id === task.input?.scenario_id)
      )
        return false;
      seen.add(task.task_id);
      return true;
    });
  return [...history, ...demoTasks.filter((task) => !seen.has(task.task_id))];
}
export function demoNetwork(): Network {
  return {
    stations: coordinates.map(([x, y], i) => ({ station_id: id(i), x, y, capacity_mbps: 100 })),
    links: edges.map(([a, b]) => ({ source_id: id(a), target_id: id(b), max_transfer_mbps: 30 })),
  };
}
function demoResult(input: TaskInput): TaskResult {
  const normal = input.scenario_id === 'normal';
  const demand = normal
    ? [44, 52, 61, 49, 41, 57, 65, 53, 36, 48]
    : [64, 72, 112, 89, 61, 97, 105, 73, 56, 68];
  const optimized = normal ? [...demand] : [74, 84, 90, 89, 71, 87, 84, 88, 62, 68];
  const before: Data[] = [],
    after: Data[] = [],
    transfers: Data[] = [];
  for (let step = 0; step < 4; step++) {
    const timestamp = new Date(Date.parse(stamp) - (3 - step) * 5 * 60000).toISOString();
    const afterDemand = [...optimized];
    if (!normal && step < 2) {
      afterDemand[2] += 12;
      afterDemand[1] -= 12;
    }
    for (let i = 0; i < 10; i++) {
      const available = true,
        capacity = 100;
      const state = (value: number) => ({
        timestamp,
        station_id: id(i),
        demand_mbps: value,
        capacity_mbps: capacity,
        served_mbps: Math.min(value, capacity),
        unmet_mbps: Math.max(0, value - capacity),
        reserve_mbps: Math.max(0, capacity - value),
        load_pct: available ? value : null,
        overloaded: value > capacity,
        risk: !available || value > 85,
        available,
        active_users: Math.round(value * 11),
        event_flag: input.scenario_id === 'event',
      });
      before.push(state(demand[i]));
      after.push(state(afterDemand[i]));
    }
    if (!normal) {
      [
        [2, 1, step < 2 ? 0 : 12],
        [2, 4, 10],
        [6, 7, 15],
        [6, 8, 6],
        [5, 0, 10],
      ]
        .filter((t) => t[2] > 0)
        .forEach(([a, b, mbps]) =>
          transfers.push({ timestamp, source_id: id(a), target_id: id(b), mbps }),
        );
    }
  }
  const metrics = (states: Data[]) => ({
    overloaded_station_minutes: states.filter((s) => s.overloaded).length * 5,
    unmet_demand_megabits: states.reduce((total, s) => total + Number(s.unmet_mbps) * 300, 0),
  });
  return {
    analysis: {
      summary: normal
        ? 'Перегрузок не обнаружено. Резерв сети достаточен.'
        : 'Выявлен риск перегрузки BS-03 и BS-07. Подготовлено перераспределение спроса на соседние станции.',
      findings: [
        'Проанализированы 10 условных станций и 30 дней синтетической истории.',
        'Спрос и доступная ёмкость проверены отдельно.',
      ],
      plan: [
        'Проверить качество исходных данных',
        'Учесть известные события',
        'Построить прогноз и проверить переносы',
      ],
      risks: ['Упрощённая модель не учитывает радиофизику и не управляет реальной сетью.'],
      relevant_files: ['ml/features.py', 'ml/predict.py'],
      acceptance_criteria: [
        'Суммарный спрос сохраняется',
        'Перенос не превышает резерв и лимит связи',
      ],
    },
    diff: '--- a/ml/features.py\n+++ b/ml/features.py\n@@ -12,3 +12,6 @@ def build_features(frame):\n     frame = frame.sort_values("timestamp")\n-    frame["mean"] = frame["demand_mbps"].rolling(3).mean()\n+    history = frame.groupby("station_id")["demand_mbps"]\n+    frame["lag_1"] = history.shift(1)\n+    frame["mean_3"] = history.transform(\n+        lambda values: values.shift(1).rolling(3).mean()\n+    )\n     return frame',
    forecast: demand.flatMap((load, i) =>
      [15, 30, 60].map((horizon) => ({
        station_id: id(i),
        forecast_at: new Date(Date.parse(stamp) + horizon * 60000).toISOString(),
        horizon_min: horizon,
        predicted_demand_mbps: Math.round(load + (horizon - 15) * 0.18),
        predicted_load_pct: Math.round(load + (horizon - 15) * 0.18),
        risk: load > 85,
        model_version: 'demo-tabular-v1',
      })),
    ),
    history: demand.flatMap((load, i) =>
      Array.from({ length: 13 }, (_, step) => ({
        station_id: id(i),
        timestamp: new Date(Date.parse(stamp) - (12 - step) * 5 * 60000).toISOString(),
        load_pct: Math.round(load - 27 + step * 2.15 + Math.sin(step * 1.6 + i) * 4),
      })),
    ),
    simulation: {
      before,
      after,
      transfers,
      comparison: { baseline: metrics(before), optimized: metrics(after) },
      warnings: [],
      unmet_demand: metrics(after).unmet_demand_megabits,
      overloaded_station_minutes: metrics(after).overloaded_station_minutes,
    },
    review: {
      status: 'approved',
      summary: 'Иллюстрация отчёта: ограничения симуляции соблюдены.',
      issues: [],
      evidence: {
        checks: {
          demand_conservation: true,
          capacity_limits: true,
          unavailable_stations: true,
          temporal_split: true,
        },
        independent: true,
        required_checks: [
          'demand_conservation',
          'capacity_limits',
          'unavailable_stations',
          'temporal_split',
        ],
      },
    },
    metrics: {
      recall: 0.92,
      precision: 0.84,
      mae_load_pct: 6.4,
      baseline_mae_load_pct: 11.2,
      horizon_min: input.horizon_min,
    },
  };
}
export function createDemoClient(initialTasks: Task[] = []): TaskClient {
  const tasks = new Map<string, Task>(
    demoHistory([...initialTasks, ...readHistory('demo')]).map((t) => [t.task_id, t]),
  );
  function get(id: string) {
    const task = tasks.get(legacyTasks[id] ?? id);
    if (!task) throw new ApiError('Демо-задача не найдена', 404);
    return task;
  }
  function current(id: string) {
    const task = get(id);
    if (demoTasks.some((t) => t.task_id === task.task_id)) return task;
    const elapsed = Date.now() - Date.parse(task.created_at),
      step = Number.isFinite(elapsed) ? Math.max(0, Math.min(4, Math.floor(elapsed / 2400))) : 4;
    const status = ['analyzing', 'developing', 'testing', 'reviewing', 'completed'][step];
    const agents = {
      analyst: step > 0 ? 'completed' : 'running',
      data_engineer: step > 1 ? 'completed' : step === 1 ? 'running' : 'pending',
      ml_engineer: step > 1 ? 'completed' : step === 1 ? 'running' : 'pending',
      runner: step > 2 ? 'completed' : step === 2 ? 'running' : 'pending',
      reviewer: step > 3 ? 'completed' : step === 3 ? 'running' : 'pending',
    };
    return {
      ...task,
      status,
      agent_statuses: agents,
      iteration: 0,
      updated_at: new Date().toISOString(),
    };
  }
  return {
    mode: 'demo',
    health: async () => true,
    getScenarios: async () => scenarios,
    getNetwork: async () => demoNetwork(),
    createTask: async (input) => {
      if (
        !input.prompt.trim() ||
        !scenarios.some((s) => s.id === input.scenario_id) ||
        ![15, 30, 60].includes(input.horizon_min)
      )
        throw new ApiError('Выберите сценарий и горизонт демонстрации', 400);
      const task = {
        ...baseTask(`demo-${crypto.randomUUID()}`, 'created', input),
        created_at: new Date().toISOString(),
        iteration: 0,
      };
      tasks.set(task.task_id, task);
      return task;
    },
    getTask: async (id) => current(id),
    getResult: async (id) => {
      const task = current(id),
        input = task.input;
      if (!input || task.status === 'failed') return { forecast: [], metrics: {} };
      const result = demoResult(input);
      if (['created', 'analyzing', 'developing'].includes(task.status))
        return {
          analysis: task.status === 'developing' ? result.analysis : null,
          forecast: [],
          metrics: {},
        };
      if (task.status === 'testing') return { ...result, simulation: null, review: null };
      if (task.status === 'reviewing') return { ...result, review: null };
      return result;
    },
  };
}
