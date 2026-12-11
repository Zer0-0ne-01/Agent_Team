import { useEffect, useState } from 'react';
import { terminal } from './domain';
import type { Task, TaskClient, TaskResult } from './domain';
interface Snapshot {
  scope: string;
  task: Task | null;
  result: TaskResult | null;
  error: string | null;
  loading: boolean;
  updatedAt: number | null;
}
export function useTask(client: TaskClient, id: string | null, interval = 2500) {
  const scope = `${client.mode}:${id}`,
    [attempt, setAttempt] = useState(0);
  const empty: Snapshot = {
    scope,
    task: null,
    result: null,
    error: null,
    loading: !!id,
    updatedAt: null,
  };
  const [snapshot, setSnapshot] = useState<Snapshot>(empty);
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    if (!id) {
      setSnapshot({
        scope,
        task: null,
        result: null,
        error: null,
        loading: false,
        updatedAt: null,
      });
      return;
    }
    setSnapshot((previous) =>
      previous.scope === scope
        ? { ...previous, error: null, loading: !previous.task }
        : { scope, task: null, result: null, error: null, loading: true, updatedAt: null },
    );
    async function poll() {
      try {
        const task = await client.getTask(id!, controller.signal);
        if (!active) return;
        setSnapshot((previous) => ({ ...previous, scope, task, loading: false }));
        const result = await client.getResult(id!, controller.signal);
        if (!active) return;
        setSnapshot({ scope, task, result, error: null, loading: false, updatedAt: Date.now() });
        if (!terminal(task.status)) timer = setTimeout(poll, interval);
      } catch (error) {
        if (active)
          setSnapshot((previous) => ({
            ...previous,
            loading: false,
            error: error instanceof Error ? error.message : 'Не удалось получить задачу',
          }));
      }
    }
    void poll();
    return () => {
      active = false;
      controller.abort();
      clearTimeout(timer);
    };
  }, [client, id, scope, interval, attempt]);
  return {
    ...(snapshot.scope === scope ? snapshot : empty),
    refresh: () => setAttempt((value) => value + 1),
  };
}
