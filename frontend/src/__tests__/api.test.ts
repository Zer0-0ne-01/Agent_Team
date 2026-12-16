import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../api';

afterEach(() => vi.unstubAllGlobals());
describe('FastAPI client', () => {
  it('sends the task contract without client-only fields', async () => {
    let body: unknown;
    vi.stubGlobal('fetch', async (_url: string, init: RequestInit) => {
      body = JSON.parse(String(init.body));
      return new Response(
        JSON.stringify({
          task_id: 'real-1',
          status: 'created',
          agent_statuses: {},
          iteration: 0,
          error: null,
          classification: 'complex',
          created_at: '2026-12-11T00:00:00Z',
          updated_at: '2026-12-11T00:00:00Z',
        }),
        { status: 202 },
      );
    });
    const task = await createApiClient('/api').createTask({
      prompt: 'Проверить сеть',
      scenario_id: 'peak',
      horizon_min: 15,
    });
    expect(body).toEqual({ prompt: 'Проверить сеть', scenario_id: 'peak', horizon_min: 15 });
    expect(task.task_id).toBe('real-1');
  });
  it('exposes FastAPI validation and station errors without demo substitution', async () => {
    vi.stubGlobal(
      'fetch',
      async () =>
        new Response(JSON.stringify({ detail: [{ msg: 'Unknown scenario_id' }] }), { status: 422 }),
    );
    await expect(createApiClient('/api').getTask('missing')).rejects.toThrow('Unknown scenario_id');
    vi.stubGlobal(
      'fetch',
      async () =>
        new Response(JSON.stringify({ detail: 'Station data is not available' }), { status: 503 }),
    );
    await expect(createApiClient('/api').getNetwork('peak')).rejects.toThrow(
      'Station data is not available',
    );
  });
  it('rejects malformed success responses and preserves a 404', async () => {
    vi.stubGlobal('fetch', async () => new Response('{}'));
    await expect(createApiClient('/api').getTask('x')).rejects.toThrow();
    vi.stubGlobal(
      'fetch',
      async () => new Response(JSON.stringify({ detail: 'Task not found' }), { status: 404 }),
    );
    await expect(createApiClient('/api').getTask('x')).rejects.toMatchObject({ status: 404 });
  });
});
