import { useEffect, useRef, useState } from 'react';
import { ApiError } from './api';
import { terminal } from './domain';
import type { Task, TaskClient } from './domain';
export interface HistoryStatus {
  loading: boolean;
  error: string | null;
  updatedAt: number | null;
  refresh: () => void;
}
export function useTaskHistory(
  client: TaskClient,
  tasks: Task[],
  enabled: boolean,
  onUpdate: (task: Task) => void,
  interval = 2500,
): HistoryStatus {
  const records = useRef(tasks),
    update = useRef(onUpdate);
  records.current = tasks;
  update.current = onUpdate;
  const [attempt, setAttempt] = useState(0);
  const [snapshot, setSnapshot] = useState({
    mode: client.mode,
    loading: false,
    error: null as string | null,
    updatedAt: null as number | null,
  });
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController(),
      missing = new Map<string, string>(),
      statuses = new Map<string, string>();
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    setSnapshot((previous) => ({
      mode: client.mode,
      loading: records.current.length > 0,
      error: null,
      updatedAt: previous.mode === client.mode ? previous.updatedAt : null,
    }));
    async function poll(all: boolean) {
      const ids = [
        ...new Set(
          records.current
            .filter(
              (task) =>
                (all || !terminal(statuses.get(task.task_id) ?? task.status)) &&
                !missing.has(task.task_id),
            )
            .map((task) => task.task_id),
        ),
      ];
      if (!ids.length) {
        if (active) setSnapshot((previous) => ({ ...previous, loading: false }));
        return;
      }
      setSnapshot((previous) => ({ ...previous, loading: true }));
      const errors = [...missing.values()];
      let successful = 0;
      for (const id of ids) {
        try {
          const task = await client.getTask(id, controller.signal);
          if (!active) return;
          statuses.set(id, task.status);
          update.current(task);
          successful++;
        } catch (error) {
          if (!active) return;
          const message = `${id}: ${error instanceof Error ? error.message : 'Не удалось обновить статус'}`;
          errors.push(message);
          if (error instanceof ApiError && error.status === 404) missing.set(id, message);
          else break;
        }
      }
      if (!active) return;
      setSnapshot((previous) => ({
        ...previous,
        mode: client.mode,
        loading: false,
        error: errors.length ? errors.join('; ') : null,
        updatedAt: successful ? Date.now() : previous.updatedAt,
      }));
      if (
        records.current.some(
          (task) =>
            !terminal(statuses.get(task.task_id) ?? task.status) && !missing.has(task.task_id),
        )
      )
        timer = setTimeout(() => void poll(false), interval);
    }
    void poll(true);
    return () => {
      active = false;
      controller.abort();
      clearTimeout(timer);
    };
  }, [client, enabled, attempt, interval]);
  const visible =
    enabled && snapshot.mode === client.mode
      ? snapshot
      : { loading: false, error: null, updatedAt: null };
  return { ...visible, refresh: () => setAttempt((value) => value + 1) };
}
