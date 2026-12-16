import { act, render, screen, within, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import App from '../App';
import { OptimizationResult } from '../components/OptimizationResult';
import { FinalReport } from '../components/FinalReport';
import { CodeDiff } from '../components/CodeDiff';

beforeEach(() => {
  localStorage.clear();
  window.location.hash = '';
});
describe('network engineer workflow', () => {
  it('opens the network demo explicitly and navigates to the report', async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole('button', { name: 'Посмотреть демо' }));
    expect(await screen.findByRole('heading', { name: 'Сеть под контролем' })).toBeInTheDocument();
    expect(screen.getAllByText(/Синтетические данные/).length).toBeGreaterThan(0);
    expect(screen.getByRole('heading', { name: 'Топология сети' })).toBeInTheDocument();
    await user.click(screen.getByRole('link', { name: 'Отчёт' }));
    expect(await screen.findByRole('heading', { name: 'Итоговый отчёт' })).toBeInTheDocument();
    expect(screen.getByText(/Агенты не запускались/)).toBeInTheDocument();
  });
  it('creates a demo task from a network scenario and adds it to browser history', async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole('button', { name: 'Посмотреть демо' }));
    await screen.findByRole('heading', { name: 'Сеть под контролем' });
    await user.click(screen.getByRole('button', { name: 'Новая задача' }));
    const dialog = screen.getByRole('dialog');
    await user.type(
      within(dialog).getByLabelText('Задача для команды'),
      'Проверить нагрузку станций у стадиона',
    );
    await user.click(within(dialog).getByRole('button', { name: 'Запустить задачу' }));
    expect(
      await within(screen.getByRole('main')).findByText('Проверить нагрузку станций у стадиона'),
    ).toBeInTheDocument();
    expect(window.location.hash).toContain('demo-');
    await user.click(screen.getByRole('link', { name: 'Задачи' }));
    expect(await screen.findByRole('heading', { name: 'Задачи команды' })).toBeInTheDocument();
    expect(
      within(screen.getByRole('main')).getByText('Проверить нагрузку станций у стадиона'),
    ).toBeInTheDocument();
  });
});

describe('result integrity', () => {
  it('does not render a zero baseline as 100 percent improvement', () => {
    render(
      <OptimizationResult
        simulation={{
          comparison: {
            baseline: { overloaded_station_minutes: 0 },
            optimized: { overloaded_station_minutes: 0 },
          },
          transfers: [],
          warnings: [],
        }}
      />,
    );
    expect(screen.getByText('Неприменимо: до оптимизации перегрузок не было')).toBeInTheDocument();
    expect(screen.queryByText(/100%/)).not.toBeInTheDocument();
  });
  it('does not infer passed independent checks from a review verdict', () => {
    render(
      <FinalReport
        result={{ forecast: [], metrics: {}, review: { status: 'approved', summary: 'Вердикт' } }}
        mode="live"
        task={null}
      />,
    );
    expect(screen.getByText('Нет данных независимой проверки')).toBeInTheDocument();
  });
  it('renders patch contents as text without interpreting markup', () => {
    render(<CodeDiff diff={'+<img src=x onerror=alert(1)>\n-safe'} />);
    expect(screen.getByText('+<img src=x onerror=alert(1)>')).toBeInTheDocument();
    expect(document.querySelector('img')).toBeNull();
  });
});

it('keeps the task route when using the skip navigation link', async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.click(screen.getByRole('button', { name: 'Посмотреть демо' }));
  await screen.findByRole('heading', { name: 'Сеть под контролем' });
  const route = window.location.hash;
  await user.click(screen.getByRole('link', { name: 'Перейти к содержимому' }));
  expect(window.location.hash).toBe(route);
  expect(screen.getByRole('main')).toHaveFocus();
});

it('shows backend errors without importing demo stations or metrics', async () => {
  const task = {
    task_id: 'live-fixture',
    status: 'failed',
    agent_statuses: { analyst: 'failed' },
    iteration: 0,
    error: 'Data Analyst service is not configured',
    classification: 'complex',
    created_at: '2026-12-11T00:00:00Z',
    updated_at: '2026-12-11T00:00:00Z',
    input: { prompt: 'Проверить сеть', scenario_id: 'peak', horizon_min: 15 },
  };
  localStorage.setItem('network-dashboard:live', JSON.stringify([task]));
  window.location.hash = '#/live/tasks/live-fixture/overview';
  vi.stubGlobal('fetch', async (url: string) => {
    const value = url.endsWith('/health')
      ? { status: 'ok' }
      : url.endsWith('/scenarios')
        ? [{ id: 'peak', name: 'Час пик', description: 'Синтетический сценарий' }]
        : url.endsWith('/stations')
          ? { detail: 'Station data is not available' }
          : url.endsWith('/result')
            ? { forecast: [], metrics: {} }
            : task;
    return new Response(JSON.stringify(value), { status: url.endsWith('/stations') ? 503 : 200 });
  });
  try {
    render(<App />);
    expect(
      await screen.findByRole('heading', { name: 'Задача требует внимания' }),
    ).toBeInTheDocument();
    expect(await screen.findByText('Data Analyst service is not configured')).toBeInTheDocument();
    expect(await screen.findByText(/Схема сценария недоступна/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Станция BS-/ })).not.toBeInTheDocument();
    expect(screen.queryByText('Демонстрация на синтетических данных')).not.toBeInTheDocument();
    expect(screen.queryByText('75')).not.toBeInTheDocument();
  } finally {
    vi.unstubAllGlobals();
  }
});

it('does not navigate on a delayed task creation after the user leaves its route', async () => {
  const user = userEvent.setup();
  window.location.hash = '#/live/overview';
  let release!: (response: Response) => void;
  const created = {
    task_id: 'live-delayed',
    status: 'completed',
    agent_statuses: {},
    iteration: 0,
    error: null,
    classification: 'complex',
    created_at: '2026-12-11T00:00:00Z',
    updated_at: '2026-12-11T00:00:00Z',
  };
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST')
      return new Promise<Response>((resolve) => {
        release = resolve;
      });
    return new Response(
      JSON.stringify(
        url.endsWith('/health')
          ? { status: 'ok' }
          : url.endsWith('/scenarios')
            ? [{ id: 'peak', name: 'Час пик', description: 'Синтетический сценарий' }]
            : url.endsWith('/result')
              ? { forecast: [], metrics: {} }
              : created,
      ),
    );
  });
  try {
    render(<App />);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Новая задача' })).toBeEnabled());
    await user.click(screen.getByRole('button', { name: 'Новая задача' }));
    await user.type(screen.getByLabelText('Задача для команды'), 'Проверить сеть');
    await user.click(screen.getByRole('button', { name: 'Запустить задачу' }));
    await act(async () => {
      window.location.hash = '#/demo/tasks/demo-peak-001/overview';
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    });
    await act(async () => release(new Response(JSON.stringify(created), { status: 202 })));
    expect(window.location.hash).toBe('#/demo/tasks/demo-peak-001/overview');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  } finally {
    vi.unstubAllGlobals();
  }
});

it('resets the after view when opening another task without optimization', async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.click(screen.getByRole('button', { name: 'Посмотреть демо' }));
  await user.click(await screen.findByRole('button', { name: 'После' }));
  await user.click(
    screen.getByRole('link', { name: /Проверить модель на повреждённом наборе данных/ }),
  );
  await screen.findByRole('heading', { name: 'Задача требует внимания' });
  expect(screen.getByRole('button', { name: 'До оптимизации' })).toHaveAttribute(
    'aria-pressed',
    'true',
  );
});

it('refreshes saved task statuses while the task list is open', async () => {
  const saved = {
    task_id: 'list-running',
    status: 'analyzing',
    agent_statuses: { analyst: 'running' },
    iteration: 0,
    error: null,
    classification: 'complex',
    created_at: '2026-12-16T00:00:00Z',
    updated_at: '2026-12-16T00:00:00Z',
    input: { prompt: 'Проверить нагрузку станций', scenario_id: 'peak', horizon_min: 15 },
  };
  localStorage.setItem('network-dashboard:live', JSON.stringify([saved]));
  window.location.hash = '#/live/tasks';
  vi.stubGlobal(
    'fetch',
    async (url: string) =>
      new Response(
        JSON.stringify(
          url.endsWith('/health')
            ? { status: 'ok' }
            : url.endsWith('/scenarios')
              ? [{ id: 'peak', name: 'Час пик', description: 'Синтетический сценарий' }]
              : { ...saved, status: 'completed', agent_statuses: { analyst: 'completed' } },
        ),
      ),
  );
  try {
    render(<App />);
    const main = screen.getByRole('main');
    expect(await within(main).findByText('Завершена')).toBeInTheDocument();
    expect(within(main).getByText('Проверить нагрузку станций')).toBeInTheDocument();
  } finally {
    vi.unstubAllGlobals();
  }
});

it('closes the mobile menu with Escape and returns keyboard focus', async () => {
  const user = userEvent.setup();
  render(<App />);
  await user.click(screen.getByRole('button', { name: 'Посмотреть демо' }));
  await screen.findByRole('heading', { name: 'Сеть под контролем' });
  const toggle = screen.getByRole('button', { name: 'Открыть меню' });
  await user.click(toggle);
  expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await user.keyboard('{Escape}');
  expect(toggle).toHaveAttribute('aria-expanded', 'false');
  expect(toggle).toHaveFocus();
});
