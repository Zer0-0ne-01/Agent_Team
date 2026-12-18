import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Dashboard } from '../components/Dashboard';
import { NetworkMap } from '../components/NetworkMap';
import { createApiClient } from '../api';
import { demoTasks } from '../demo';
import { normalizeNetwork, normalizeResult } from '../domain';
import type { StationView, TaskResult } from '../domain';
const base = {
  scenarios: [],
  mode: 'live' as const,
  loading: false,
  error: null,
  updatedAt: null,
  onRefresh: () => {},
  onCreate: () => {},
  canCreate: false,
};
describe('network data completeness', () => {
  it('does not invent a horizon for a direct task link without input metadata', () => {
    render(
      <Dashboard
        {...base}
        client={createApiClient()}
        task={{ ...demoTasks[0], task_id: 'live-direct', input: undefined, status: 'failed' }}
        result={{ forecast: [], metrics: {} }}
      />,
    );
    expect(screen.queryByText('+15')).not.toBeInTheDocument();
    expect(screen.getByText('Не передан')).toBeInTheDocument();
  });
  it('distinguishes evaluated stations from stations with unknown load in the risk count', async () => {
    const client = {
      ...createApiClient(),
      getNetwork: async () =>
        normalizeNetwork({
          stations: [
            { station_id: 'A', x: 0, y: 0, capacity_mbps: 100 },
            { station_id: 'B', x: 1, y: 1, capacity_mbps: 100 },
          ],
        }),
    };
    const result: TaskResult = {
      metrics: {},
      forecast: [
        {
          station_id: 'A',
          forecast_at: '2026-12-11T00:00:00Z',
          horizon_min: 15,
          predicted_demand_mbps: 50,
          predicted_load_pct: 50,
        },
      ],
    };
    render(
      <Dashboard
        {...base}
        client={client}
        task={{ ...demoTasks[0], task_id: 'live-partial' }}
        result={result}
      />,
    );
    expect(await screen.findByText('из 1 с данными')).toBeInTheDocument();
    expect(screen.getByText('1 без данных о нагрузке')).toBeInTheDocument();
  });
  it('keeps twenty stations without coordinates inside the interactive map', () => {
    const stations: StationView[] = Array.from({ length: 20 }, (_, index) => ({
      station_id: `BS-${index + 1}`,
      x: null,
      y: null,
      capacity_mbps: 100,
      load: null,
      demand: null,
      level: 'unknown',
    }));
    let selected = '';
    render(
      <NetworkMap
        stations={stations}
        links={[]}
        selected="BS-1"
        onSelect={(id) => {
          selected = id;
        }}
      />,
    );
    const nodes = screen.getAllByRole('button');
    expect(nodes).toHaveLength(20);
    for (const node of nodes) {
      const circle = node.querySelector('.station-ring')!;
      expect(Number(circle.getAttribute('cx'))).toBeGreaterThanOrEqual(26);
      expect(Number(circle.getAttribute('cx'))).toBeLessThanOrEqual(754);
      expect(Number(circle.getAttribute('cy'))).toBeGreaterThanOrEqual(26);
      expect(Number(circle.getAttribute('cy'))).toBeLessThanOrEqual(290);
    }
    fireEvent.click(nodes[19]);
    expect(selected).toBe('BS-20');
  });
});

it('spaces large observed networks without overlapping station rows', () => {
  const stations: StationView[] = Array.from({ length: 73 }, (_, i) => ({
    station_id: `Site ${i}`,
    x: null,
    y: null,
    capacity_mbps: null,
    load: 30,
    level: 'normal',
    demand: null,
  }));
  const { container } = render(
    <NetworkMap stations={stations} links={[]} selected="Site 0" onSelect={() => {}} />,
  );
  const rings = Array.from(container.querySelectorAll('.station-ring'));
  const rows = [...new Set(rings.map((node) => Number(node.getAttribute('cy'))))].sort(
    (a, b) => a - b,
  );
  expect(rows.every((y, i) => i === 0 || y - rows[i - 1] >= 70)).toBe(true);
});

it('uses the calculation network snapshot instead of changed source files', async () => {
  const client = {
    ...createApiClient(),
    getNetwork: async () =>
      normalizeNetwork({ stations: [{ station_id: 'changed', capacity_mbps: 50 }] }),
  };
  render(
    <Dashboard
      {...base}
      client={client}
      task={{ ...demoTasks[0], task_id: 'persisted' }}
      result={normalizeResult({
        network: { stations: [{ station_id: 'original', capacity_mbps: 100 }], links: [] },
        forecast: [],
      })}
    />,
  );
  expect(await screen.findByRole('button', { name: /Станция original/ })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Станция changed/ })).not.toBeInTheDocument();
});

it('keeps station positions when a snapshot changes row order', () => {
  const stations: StationView[] = ['Б', 'А', 'В'].map((station_id) => ({
    station_id, x: null, y: null, capacity_mbps: 100,
    load: 95, demand: 95, level: 'risk',
  }));
  const { container, rerender } = render(
    <NetworkMap stations={stations} links={[]} selected="А" onSelect={() => {}} />,
  );
  const positions = () => Object.fromEntries(
    [...container.querySelectorAll('.station')].map((node) => [
      node.querySelector('.station-name')?.textContent,
      [node.querySelector('.station-ring')?.getAttribute('cx'),
       node.querySelector('.station-ring')?.getAttribute('cy')],
    ]),
  );
  const before = positions();
  rerender(<NetworkMap stations={[...stations].reverse()} links={[]} selected="А" onSelect={() => {}} />);
  expect(positions()).toEqual(before);
});
