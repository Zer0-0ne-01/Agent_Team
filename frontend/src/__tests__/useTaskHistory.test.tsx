import { act, renderHook, waitFor } from '@testing-library/react';
import { useCallback, useState } from 'react';
import { describe, expect, it } from 'vitest';
import { ApiError, createApiClient } from '../api';
import { useTaskHistory } from '../useTaskHistory';
import type { Task, TaskClient } from '../domain';
const task = (id: string, status = 'analyzing'): Task => ({
  task_id: id,
  status,
  agent_statuses: {},
  iteration: 0,
  error: null,
  classification: 'complex',
  created_at: '2026-12-16T00:00:00Z',
  updated_at: '2026-12-16T00:00:00Z',
});
function useHistory(client: TaskClient, initial: Task[], interval = 20) {
  const [tasks, setTasks] = useState(initial);
  const update = useCallback(
    (next: Task) =>
      setTasks((previous) =>
        previous.map((old) =>
          old.task_id === next.task_id ? { ...old, ...next, input: old.input } : old,
        ),
      ),
    [],
  );
  return { ...useTaskHistory(client, tasks, true, update, interval), tasks };
}
describe('task list polling', () => {
  it('updates active tasks and stops requests after a terminal status', async () => {
    let calls = 0;
    const client = {
      ...createApiClient(),
      getTask: async (id: string) => task(id, ++calls === 1 ? 'analyzing' : 'completed'),
    };
    const { result } = renderHook(() => useHistory(client, [task('A')]));
    await waitFor(() => expect(result.current.tasks[0].status).toBe('completed'));
    await new Promise((resolve) => setTimeout(resolve, 60));
    expect(calls).toBe(2);
  });
  it('rechecks terminal history once on entry for final warnings', async () => {
    let calls = 0;
    const client = {
      ...createApiClient(),
      getTask: async (id: string) => {
        calls++;
        return task(id, 'completed_with_warnings');
      },
    };
    const { result } = renderHook(() => useHistory(client, [task('A', 'completed')]));
    await waitFor(() => expect(result.current.tasks[0].status).toBe('completed_with_warnings'));
    await new Promise((resolve) => setTimeout(resolve, 60));
    expect(calls).toBe(1);
  });
  it('preserves known state on network failure and supports a manual retry', async () => {
    let calls = 0;
    const client = {
      ...createApiClient(),
      getTask: async (id: string) => {
        if (++calls === 1) throw new Error('Сеть недоступна');
        return task(id, 'completed');
      },
    };
    const { result } = renderHook(() => useHistory(client, [task('A')], 10000));
    await waitFor(() => expect(result.current.error).toContain('Сеть недоступна'));
    expect(result.current.tasks[0].status).toBe('analyzing');
    act(() => result.current.refresh());
    await waitFor(() => expect(result.current.tasks[0].status).toBe('completed'));
    expect(result.current.error).toBeNull();
  });
  it('continues refreshing existing tasks when another saved task is missing', async () => {
    const client = {
      ...createApiClient(),
      getTask: async (id: string) => {
        if (id === 'missing') throw new ApiError('Task not found', 404);
        return task(id, 'completed');
      },
    };
    const { result } = renderHook(() => useHistory(client, [task('missing'), task('A')]));
    await waitFor(() => expect(result.current.tasks[1].status).toBe('completed'));
    expect(result.current.error).toContain('missing');
  });
  it('aborts old requests and ignores their late results after changing source', async () => {
    let release!: (next: Task) => void;
    let signal: AbortSignal | undefined;
    const seen: Task[] = [];
    const live = {
      ...createApiClient(),
      getTask: async (_id: string, current?: AbortSignal) => {
        signal = current;
        return new Promise<Task>((resolve) => {
          release = resolve;
        });
      },
    };
    const demo = {
      ...createApiClient(),
      mode: 'demo' as const,
      getTask: async (id: string) => task(id, 'completed'),
    };
    const update = (next: Task) => seen.push(next);
    const { rerender } = renderHook(
      ({ client, items }) => useTaskHistory(client, items, true, update, 20),
      { initialProps: { client: live as TaskClient, items: [task('A')] } },
    );
    rerender({ client: demo, items: [task('demo-B')] });
    await waitFor(() => expect(seen.map((value) => value.task_id)).toEqual(['demo-B']));
    expect(signal?.aborted).toBe(true);
    await act(async () => release(task('A', 'completed')));
    expect(seen.map((value) => value.task_id)).toEqual(['demo-B']);
  });
});
