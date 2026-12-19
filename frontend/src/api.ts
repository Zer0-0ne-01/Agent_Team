import { normalizeNetwork, normalizeResult, object, rows, taskFromJson } from './domain';
import type { TaskClient } from './domain';
export class ApiError extends Error {
  status: number;
  constructor(message: string, status = 0) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}
export function createApiClient(base = import.meta.env.VITE_API_BASE_URL || '/api'): TaskClient {
  const root = base.replace(/\/$/, '');
  async function request(path: string, options: RequestInit = {}) {
    const timeout = AbortSignal.timeout(12000);
    const signal = options.signal ? AbortSignal.any([options.signal, timeout]) : timeout;
    let response: Response;
    try {
      response = await fetch(`${root}${path}`, {
        ...options,
        signal,
        headers: { 'Content-Type': 'application/json', ...options.headers },
      });
    } catch (error) {
      if (options.signal?.aborted) throw error;
      throw new ApiError(
        timeout.aborted
          ? 'Backend не ответил за 12 секунд. Повторите запрос.'
          : 'Нет связи с backend. Проверьте запуск FastAPI.',
      );
    }
    let data: unknown;
    try {
      data = await response.json();
    } catch {
      throw new ApiError('Backend вернул ответ без JSON', response.status);
    }
    if (!response.ok) {
      const detail = object(data).detail;
      const message =
        typeof detail === 'string'
          ? detail
          : Array.isArray(detail)
            ? rows(detail)
                .map((d) => {
                  const field = Array.isArray(d.loc) ? d.loc.slice(1).join('.') : '';
                  if (field === 'use_llm' && d.type === 'extra_forbidden')
                    return 'Backend не поддерживает use_llm. Обновите проект и перезапустите start_site.py.';
                  return [field, d.msg || 'Ошибка валидации'].filter(Boolean).join(': ');
                })
                .join('; ')
            : `Ошибка API: ${response.status}`;
      throw new ApiError(message, response.status);
    }
    return data;
  }
  return {
    mode: 'live',
    retryAgent: async (id, role) =>
      taskFromJson(
        await request(`/tasks/${encodeURIComponent(id)}/agents/${encodeURIComponent(role)}/retry`, {
          method: 'POST',
        }),
      ),
    getTask: async (id, signal) =>
      taskFromJson(await request(`/tasks/${encodeURIComponent(id)}`, { signal })),
    getResult: async (id, signal) =>
      normalizeResult(await request(`/tasks/${encodeURIComponent(id)}/result`, { signal })),
    createTask: async (input, signal) =>
      taskFromJson(
        await request('/tasks', {
          method: 'POST',
          body: JSON.stringify({
            prompt: input.prompt,
            ...(input.use_llm ? { use_llm: true } : {}),
            scenario_id: input.scenario_id,
            horizon_min: input.horizon_min,
          }),
          signal,
        }),
      ),
    getScenarios: async (signal) =>
      rows(await request('/scenarios', { signal }))
        .filter((s) => typeof s.id === 'string' && typeof s.name === 'string')
        .map((s) => ({
          synthetic_data: typeof s.synthetic_data === 'boolean' ? s.synthetic_data : undefined,
          id: String(s.id),
          name: String(s.name),
          description: typeof s.description === 'string' ? s.description : '',
        })),
    getNetwork: async (scenario, signal) =>
      normalizeNetwork(
        await request(`/scenarios/${encodeURIComponent(scenario)}/stations`, { signal }),
      ),
    health: async (signal) => object(await request('/health', { signal })).status === 'ok',
  };
}
