import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useTask } from '../useTask';
import type { Task, TaskClient, TaskResult } from '../domain';

const task = (id: string, status = 'analyzing'): Task => ({
  task_id: id,
  status,
  agent_statuses: {},
  iteration: 0,
  error: null,
  classification: 'complex',
  created_at: '2026-12-11T00:00:00Z',
  updated_at: '2026-12-11T00:00:00Z',
});
const result: TaskResult = { forecast: [], metrics: {} };
function client(getTask: TaskClient['getTask']): TaskClient {
  return {
    mode: 'live',
    getTask,
    getResult: async () => result,
    getScenarios: async () => [],
    getNetwork: async () => ({ stations: [], links: [] }),
    createTask: async () => task('new'),
    health: async () => true,
  };
}

describe('task polling', () => {
  it('publishes a terminal task together with its result', async () => {
    let release!: (value: TaskResult) => void;
    const api = client(async () => task('A', 'completed'));
    api.getResult = async () => new Promise((resolve) => { release = resolve; });
    const { result: state } = renderHook(() => useTask(api, 'A'));
    await waitFor(() => expect(release).toBeDefined());
    expect(state.current.task).toBeNull();
    await act(async () => release(result));
    expect(state.current.task?.status).toBe('completed');
    expect(state.current.result).toEqual(result);
  });
  it('retains known topology through partial network snapshots for the same task', async () => {
    const api = client(async () => task('A', 'reviewing'));
    const network = {
      stations: ['A', 'B'].map((station_id) => ({
        station_id, x: null, y: null, capacity_mbps: 100,
      })),
      links: [{ source_id: 'A', target_id: 'B', max_transfer_mbps: 25 }],
    };
    let calls = 0;
    api.getResult = async () => ({
      ...result, network: ++calls === 1 ? network : { ...network, links: [] },
    });
    const { result: state, unmount } = renderHook(() => useTask(api, 'A', 25));
    await waitFor(() => expect(calls).toBeGreaterThan(1));
    expect(state.current.result?.network?.links).toEqual(network.links);
    unmount();
  });
  it('retains a calculated map while the same task is reviewing a single role', async () => {
    const api = client(async () => task('A', 'reviewing'));
    const network = {
      stations: ['A', 'B'].map((station_id) => ({
        station_id,
        x: null,
        y: null,
        capacity_mbps: 100,
      })),
      links: [{ source_id: 'A', target_id: 'B', max_transfer_mbps: 25 }],
    };
    const simulation = { before: [{ station_id: 'A', load_pct: 95 }] };
    let calls = 0;
    api.getResult = async () => (++calls === 1 ? { ...result, network, simulation } : result);
    const { result: state, unmount } = renderHook(() => useTask(api, 'A', 25));
    await waitFor(() => expect(calls).toBeGreaterThan(1));
    expect(state.current.result?.network).toEqual(network);
    expect(state.current.result?.simulation).toEqual(simulation);
    unmount();
  });
  it('stops polling when a terminal task and its result have arrived', async () => {
    const getTask = vi.fn(async () => task('A', 'completed'));
    const api = client(getTask);
    const { result: state, unmount } = renderHook(() => useTask(api, 'A', 20));
    await waitFor(() => expect(state.current.task?.status).toBe('completed'));
    await new Promise((resolve) => setTimeout(resolve, 65));
    expect(getTask).toHaveBeenCalledTimes(1);
    expect(state.current.result).toEqual(result);
    unmount();
  });
  it('ignores a late response from the previous task', async () => {
    let release!: (value: Task) => void;
    const api = client(async (id) =>
      id === 'A'
        ? new Promise((resolve) => {
            release = resolve;
          })
        : task('B', 'completed'),
    );
    const { result: state, rerender } = renderHook(({ id }) => useTask(api, id, 20), {
      initialProps: { id: 'A' },
    });
    rerender({ id: 'B' });
    await waitFor(() => expect(state.current.task?.task_id).toBe('B'));
    await act(async () => release(task('A', 'completed')));
    expect(state.current.task?.task_id).toBe('B');
  });
  it('preserves the last response when the next poll fails and supports retry', async () => {
    let requests = 0;
    const api = client(async () => {
      requests++;
      if (requests === 2) throw new Error('Сеть недоступна');
      return task('A', requests > 2 ? 'completed' : 'analyzing');
    });
    const { result: state } = renderHook(() => useTask(api, 'A', 15));
    await waitFor(() => expect(state.current.error).toContain('Сеть недоступна'));
    expect(state.current.task?.task_id).toBe('A');
    act(() => state.current.refresh());
    await waitFor(() => expect(state.current.task?.status).toBe('completed'));
    expect(state.current.error).toBeNull();
  });
  it('aborts the active request on unmount', async () => {
    let signal: AbortSignal | undefined;
    const api = client(async (_id, s) => {
      signal = s;
      return new Promise(() => {});
    });
    const { unmount } = renderHook(() => useTask(api, 'A'));
    unmount();
    expect(signal?.aborted).toBe(true);
  });
});
