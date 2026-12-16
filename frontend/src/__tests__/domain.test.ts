import { describe, expect, it } from 'vitest';
import {
  taskFromJson,
  numberValue,
  riskLevel,
  reduction,
  normalizeNetwork,
  networkStations,
} from '../domain';
import { readHistory, saveTask } from '../storage';

describe('network values', () => {
  it('distinguishes missing and invalid values from zero', () => {
    expect([null, undefined, '', ' ', 'oops', Infinity].map(numberValue)).toEqual([
      null,
      null,
      null,
      null,
      null,
      null,
    ]);
    expect(numberValue('0')).toBe(0);
  });
  it('uses strict risk thresholds and identifies unavailable stations', () => {
    expect([85, 85.1, 100, 100.1, null].map((v) => riskLevel(v))).toEqual([
      'normal',
      'risk',
      'risk',
      'overload',
      'unknown',
    ]);
    expect(riskLevel(0, false)).toBe('offline');
  });
  it('does not claim an improvement for a zero or missing baseline', () => {
    expect(reduction(0, 0)).toBeNull();
    expect(reduction(null, 10)).toBeNull();
    expect(reduction(40, 10)).toBe(75);
    expect(reduction(10, 20)).toBe(-100);
  });
  it('normalizes CSV strings and never fabricates links', () => {
    expect(
      normalizeNetwork({ stations: [{ station_id: 'BS-01', x: '0', y: '3', capacity_mbps: '0' }] }),
    ).toEqual({ stations: [{ station_id: 'BS-01', x: 0, y: 3, capacity_mbps: 0 }], links: [] });
    expect(normalizeNetwork({ stations: null })).toEqual({ stations: [], links: [] });
  });
  it('does not turn a zero capacity or an absent load into normal traffic', () => {
    const stations = normalizeNetwork({
      stations: [
        { station_id: 'A', capacity_mbps: '0' },
        { station_id: 'B', capacity_mbps: '100' },
      ],
    }).stations;
    const view = networkStations(stations, { forecast: [], metrics: {} }, 'before', 15);
    expect(view.map((s) => s.level)).toEqual(['offline', 'unknown']);
    expect(view[0].load).toBeNull();
  });
});

describe('browser task history', () => {
  it('keeps demo tasks separate from backend tasks', () => {
    localStorage.clear();
    saveTask('demo', {
      task_id: 'demo-1',
      status: 'completed',
      agent_statuses: {},
      iteration: 0,
      error: null,
      classification: 'complex',
      created_at: '2026-12-11T00:00:00Z',
      updated_at: '2026-12-11T00:00:00Z',
    });
    expect(readHistory('live')).toEqual([]);
    expect(readHistory('demo')[0].task_id).toBe('demo-1');
  });
  it('recovers from corrupted or unavailable browser storage', () => {
    localStorage.setItem('network-dashboard:live', '{invalid');
    expect(readHistory('live')).toEqual([]);
    const spy = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied');
    });
    expect(readHistory('live')).toEqual([]);
    spy.mockRestore();
  });
});

it('uses available capacity from simulation for an offline station', () => {
  const stations = normalizeNetwork({
    stations: [{ station_id: 'A', capacity_mbps: '100' }],
  }).stations;
  const actual = networkStations(
    stations,
    {
      forecast: [],
      metrics: {},
      simulation: {
        before: [
          { station_id: 'A', capacity_mbps: 0, available: false, load_pct: null, demand_mbps: 48 },
        ],
      },
    },
    'before',
    15,
  )[0];
  expect(actual.capacity_mbps).toBe(0);
  expect(actual.level).toBe('offline');
  expect(actual.load).toBeNull();
});

it('keeps an unknown revision count unknown', () => {
  for (const iteration of [undefined, null, '', -1, 3, 'invalid']) {
    expect(
      taskFromJson({ task_id: 'live-unknown', status: 'revision', iteration }).iteration,
    ).toBeNull();
  }
  expect(taskFromJson({ task_id: 'live-known', status: 'revision', iteration: 2 }).iteration).toBe(
    2,
  );
});

it('preserves task order and input when refreshing stored statuses', () => {
  localStorage.clear();
  const task = taskFromJson({ task_id: 'older', status: 'analyzing' });
  const input = { prompt: 'Check the network', scenario_id: 'peak', horizon_min: 30 };
  saveTask('live', { ...task, input });
  saveTask('live', { ...task, task_id: 'latest' });
  saveTask('live', { ...task, task_id: 'latest', status: 'completed' });
  saveTask('live', { ...task, status: 'failed' });
  const restored = readHistory('live');
  expect(restored.map((item) => item.task_id)).toEqual(['latest', 'older']);
  expect(restored[1].input).toEqual(input);
  expect(restored[1].status).toBe('failed');
});
