import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { AgentStatus } from '../components/AgentStatus';
import { NetworkMap } from '../components/NetworkMap';
import { TaskForm } from '../components/TaskForm';
import { demoTasks } from '../demo';
import { networkStations, normalizeNetwork } from '../domain';

it('submits the GigaChat opt-in without changing the task contract', async () => {
  const create = vi.fn().mockResolvedValue(undefined);
  render(<TaskForm mode="live" scenarios={[
    { id: 'normal', name: 'Последний срез', description: 'Синтетические данные' },
  ]} onClose={() => {}} onCreate={create} />);
  const option = screen.getByRole('checkbox', { name: /Подключить GigaChat/ });
  expect(screen.getByText(/Cloud.ru/)).toBeInTheDocument();
  fireEvent.click(option);
  fireEvent.change(screen.getByLabelText('Задача для команды'), {
    target: { value: 'Проверь ёмкость сети' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Запустить задачу' }));
  await waitFor(() => expect(create).toHaveBeenCalledWith({
    prompt: 'Проверь ёмкость сети', scenario_id: 'normal', horizon_min: 15, use_llm: true,
  }));
});

it('labels a retry of the primary model as the primary route', () => {
  render(<AgentStatus task={{
    ...demoTasks[0],
    input: { prompt: 'Проверь сеть', scenario_id: 'normal', horizon_min: 15, use_llm: true },
  }} analysis={{ llm_attempts: [{
    role: 'Data Analyst', model: 'example/model:free', attempt: 2, fallback: false,
    pricing: 'free', pricing_http: 200,
  }] }} />);
  expect(screen.getByText('Основной')).toBeInTheDocument();
  expect(screen.getByText('Бесплатный')).toBeInTheDocument();
  expect(screen.queryByText('Резервный')).not.toBeInTheDocument();
});

it('copies only diagnostic fields and retries one role', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  const prior = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
  try {
    const task = {
      ...demoTasks[0],
      status: 'completed_with_warnings',
      input: { prompt: 'Проверь риск', scenario_id: 'lte_stress', horizon_min: 15, use_llm: true },
    };
    const retry = vi.fn().mockResolvedValue(task),
      refresh = vi.fn();
    render(
      <AgentStatus
        task={task}
        analysis={{
          llm_attempts: [
            {
              role: 'Data Analyst',
              http: 429,
              model: 'ai-sage/GigaChat3.5-432B-A28B',
              provider: 'Example',
              outcome: 'HTTP 429',
              reasoning: 'private',
              prompt: task.input.prompt,
            },
          ],
        }}
        retry={retry}
        onRefresh={refresh}
      />,
    );
    fireEvent.click(screen.getAllByText(/Диагностика/)[0]);
    expect(screen.getByText('Example')).toBeInTheDocument();
    fireEvent.click(screen.getAllByText('Копировать диагностику')[0]);
    await waitFor(() => expect(writeText).toHaveBeenCalledOnce());
    const report = writeText.mock.calls[0][0];
    expect(report).toContain('HTTP 429');
    expect(report).not.toContain('private');
    expect(report).not.toContain(task.input.prompt);
    fireEvent.click(screen.getAllByText('Повторить агента')[0]);
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(retry).toHaveBeenCalledWith(task.task_id, 'analyst');
  } finally {
    if (prior) Object.defineProperty(navigator, 'clipboard', prior);
    else Reflect.deleteProperty(navigator, 'clipboard');
  }
});

it('waits for load instead of showing blue placeholders and retains model links after transfer', () => {
  const net = normalizeNetwork({
    stations: [{ station_id: 'А' }, { station_id: 'Б' }],
    links: [{ source_id: 'А', target_id: 'Б', max_transfer_mbps: 25 }],
  });
  const result = {
    forecast: [],
    metrics: {},
    simulation: {
      before: [
        { station_id: 'А', load_pct: 120 },
        { station_id: 'Б', load_pct: 20 },
      ],
      after: [
        { station_id: 'А', load_pct: 100 },
        { station_id: 'Б', load_pct: 40 },
      ],
    },
  };
  const props = { real: true, stress: true, links: net.links, selected: 'А', onSelect: vi.fn() };
  const { container, rerender } = render(
    <NetworkMap {...props} pending stations={networkStations(net.stations, null, 'before', 15)} />,
  );
  expect(screen.getByText('Рассчитываем нагрузку')).toBeInTheDocument();
  expect(container.querySelector('.station.unknown')).toBeNull();
  rerender(
    <NetworkMap {...props} stations={networkStations(net.stations, result, 'before', 15)} />,
  );
  expect(container.querySelector('.station.overload')).toBeInTheDocument();
  const ring = container.querySelector('.station-ring')?.outerHTML;
  rerender(<NetworkMap {...props} stations={networkStations(net.stations, result, 'after', 15)} />);
  expect(container.querySelector('.station.overload')).toBeNull();
  expect(container.querySelector('.network-link')).toBeInTheDocument();
  expect(container.querySelector('.station-ring')?.outerHTML).toEqual(ring);
});
