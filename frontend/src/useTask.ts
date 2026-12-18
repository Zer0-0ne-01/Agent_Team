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
    let failures = 0;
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
        const result = await client.getResult(id!, controller.signal);
        if (!active) return;
        failures = 0;
        setSnapshot((previous) => {
          const old = previous.scope === scope ? previous.result : null;
          const network = result.network?.stations.length ? result.network : old?.network;
          const ids = new Set(network?.stations.map((station) => station.station_id));
          const retainedLinks = old?.network?.links.filter(
            (link) => ids.has(link.source_id) && ids.has(link.target_id),
          );
          const current =
            old && !terminal(task.status)
              ? {
                  ...result,
                  network: network && !network.links.length && retainedLinks?.length
                    ? { ...network, links: retainedLinks }
                    : network,
                  simulation: result.simulation || old.simulation,
                  forecast: result.forecast.length ? result.forecast : old.forecast,
                  history: result.history?.length ? result.history : old.history,
                }
              : result;
          return {
            scope,
            task,
            result: current,
            error: null,
            loading: false,
            updatedAt: Date.now(),
          };
        });
        if (!terminal(task.status)) timer = setTimeout(poll, interval);
      } catch (error) {
        if (active && ++failures <= 3)
          timer = setTimeout(poll, Math.max(1000, interval) * failures);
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
