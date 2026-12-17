import { waitFor, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';
import { createDemoClient, demoTasks, scenarios } from '../demo';
import { object, rows } from '../domain';

beforeEach(() => {
  localStorage.clear();
  window.location.hash = '';
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('successful demo catalogue', () => {
  it('only offers successful examples and no failure scenario', async () => {
    const client = createDemoClient();
    expect(demoTasks.every((t) => t.status === 'completed' && t.error === null)).toBe(true);
    expect(scenarios.map((s) => s.id)).toEqual(['peak', 'event', 'normal']);
    for (const task of demoTasks) {
      const result = await client.getResult(task.task_id);
      expect(object(result.review).status).toBe('approved');
      expect(result.simulation?.warnings).toEqual([]);
      expect(rows(result.simulation?.after).length).toBeGreaterThan(0);
    }
  });
  it('repairs obsolete built-in records and handles their old addresses', async () => {
    const stale = { ...demoTasks[0], status: 'failed', error: 'Old error' };
    const client = createDemoClient([stale]);
    expect((await client.getTask(stale.task_id)).status).toBe('completed');
    expect((await client.getTask('demo-error-003')).status).toBe('completed');
    expect((await client.getTask('demo-reserve-002')).status).toBe('completed');
  });
  it('does not reintroduce a retired failure through browser history', async () => {
    localStorage.setItem(
      'network-dashboard:demo',
      JSON.stringify([
        { ...demoTasks[0], task_id: 'demo-error-003', status: 'failed', error: 'Old error' },
      ]),
    );
    window.location.hash = '#/demo/tasks';
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Задачи команды' })).toBeInTheDocument();
    expect(
      within(screen.getByRole('main')).queryByText('Ошибка', { exact: true }),
    ).not.toBeInTheDocument();
  });
});

describe('public static demo', () => {
  it('opens a complete demo without API access or a backend toggle', async () => {
    vi.stubEnv('VITE_DEMO_ONLY', 'true');
    const fetch = vi.fn().mockRejectedValue(new Error('API is unavailable'));
    vi.stubGlobal('fetch', fetch);
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Сеть под контролем' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Backend' })).not.toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });
  it('keeps direct live links inside the static demo', async () => {
    vi.stubEnv('VITE_DEMO_ONLY', 'true');
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('No API')));
    window.location.hash = '#/live/tasks/private-id/overview';
    render(<App />);
    expect(await screen.findByRole('heading', { name: 'Топология сети' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Demo' })).toHaveAttribute('aria-pressed', 'true');
    expect(fetch).not.toHaveBeenCalled();
    expect(window.location.hash).toBe('#/demo/tasks/demo-peak-001/overview');
  });
  it('creates a new demo and reaches a successful report without a server', async () => {
    vi.stubEnv('VITE_DEMO_ONLY', 'true');
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('No API')));
    const user = userEvent.setup();
    render(<App />);
    await screen.findByRole('heading', { name: 'Сеть под контролем' });
    await user.click(screen.getByRole('button', { name: 'Создать задачу' }));
    await user.type(screen.getByLabelText('Задача для команды'), 'Показать работу демонстрации');
    await user.selectOptions(screen.getByLabelText('Сценарий сети'), 'normal');
    await user.click(screen.getByRole('button', { name: 'Запустить задачу' }));
    await screen.findByText('Показать работу демонстрации', { selector: 'main p' });
    const date = Date.now;
    vi.spyOn(Date, 'now').mockImplementation(() => date() + 20000);
    await user.click(screen.getByRole('link', { name: 'Задачи' }));
    await screen.findByRole('heading', { name: 'Задачи команды' });
    const row = screen.getByRole('main').querySelector('.task-row')!;
    await waitFor(() => expect(row).toHaveTextContent('Завершена'));
    await user.click(row);
    await screen.findByRole('heading', { name: 'Сеть под контролем' });
    await user.click(screen.getByRole('link', { name: 'Отчёт' }));
    await screen.findByRole('heading', { name: 'Итоговый отчёт' });
    expect(within(screen.getByRole('main')).queryByRole('alert')).not.toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });
});

it('keeps the public-demo build isolated even when the optional flag is false', async () => {
  vi.stubEnv('MODE', 'public-demo');
  vi.stubEnv('VITE_DEMO_ONLY', 'false');
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('No API')));
  render(<App />);
  expect(await screen.findByRole('heading', { name: 'Сеть под контролем' })).toBeInTheDocument();
  expect(fetch).not.toHaveBeenCalled();
});
