import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createDemoClient } from '../demo';
import { object, rows } from '../domain';

beforeEach(() => localStorage.clear());
afterEach(() => vi.useRealTimers());
describe('demo evidence', () => {
  it('does not publish the reviewer verdict before the reviewer finishes', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-11T00:00:00Z'));
    const client = createDemoClient();
    const task = await client.createTask({
      prompt: 'Проверить сеть',
      scenario_id: 'peak',
      horizon_min: 15,
    });
    vi.setSystemTime(new Date('2026-12-11T00:00:05Z'));
    expect((await client.getTask(task.task_id)).status).toBe('testing');
    expect((await client.getResult(task.task_id)).review).toBeNull();
    vi.setSystemTime(new Date('2026-12-11T00:00:08Z'));
    expect((await client.getTask(task.task_id)).status).toBe('reviewing');
    expect((await client.getResult(task.task_id)).review).toBeNull();
    vi.setSystemTime(new Date('2026-12-11T00:00:12Z'));
    expect(object((await client.getResult(task.task_id)).review).status).toBe('approved');
  });
  it('keeps demand and transfer limits consistent in the successful example', async () => {
    const client = createDemoClient(),
      network = await client.getNetwork('peak');
    const simulation = (await client.getResult('demo-peak-001')).simulation;
    const before = rows(simulation?.before),
      after = rows(simulation?.after);
    const timestamps = [...new Set(before.map((row) => row.timestamp))];
    for (const timestamp of timestamps) {
      const sum = (states: typeof before) =>
        states
          .filter((row) => row.timestamp === timestamp)
          .reduce((total, row) => total + Number(row.demand_mbps), 0);
      expect(sum(after)).toBe(sum(before));
    }
    for (const transfer of rows(simulation?.transfers)) {
      const link = network.links.find(
        (link) => link.source_id === transfer.source_id && link.target_id === transfer.target_id,
      );
      expect(link).toBeDefined();
      expect(Number(transfer.mbps)).toBeLessThanOrEqual(link!.max_transfer_mbps!);
    }
  });
});
