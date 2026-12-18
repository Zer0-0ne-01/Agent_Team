import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ForecastChart } from '../components/ForecastChart';
import { AgentStatus } from '../components/AgentStatus';
import { OptimizationResult } from '../components/OptimizationResult';
import { FinalReport } from '../components/FinalReport';
import { normalizeResult, taskFromJson } from '../domain';

const task = () =>
  taskFromJson({
    task_id: 'csv-task',
    status: 'completed',
    execution_kind: 'csv',
    agent_statuses: {
      analyst: 'completed',
      data_engineer: 'completed',
      ml_engineer: 'completed',
      runner: 'completed',
      reviewer: 'skipped',
    },
    input: { prompt: 'Check the observations', scenario_id: 'peak', horizon_min: 30 },
  });
const result = (synthetic = true) =>
  normalizeResult({
    execution_kind: 'csv',
    forecast: [],
    metrics: { mae_mbps: 23.38 },
    provenance: {
      source: 'data/traffic.csv',
      synthetic_data: synthetic,
      method: 'last-value-v1',
      row_count: 86400,
      observation_at: '2026-01-30T23:55:00Z',
    },
    review: {
      status: 'computed',
      summary: 'Расчёт выполнен',
      evidence: {
        independent: false,
        checks: { demand_conservation: true },
        required_checks: ['demand_conservation'],
      },
    },
  });

describe('computed data workflow', () => {
  it('keeps the local report and shows a failed recommendation separately', () => {
    const warning = 'ИИ-рекомендации недоступны';
    const analysis = { llm_attempts: [
      { role: 'Data Analyst', model: 'ai-sage/GigaChat3.5-432B-A28B', http: 429, outcome: 'HTTP 429', elapsed_ms: 320 },
    ] };
    render(<FinalReport mode="live" result={{ ...result(false), analysis }}
      task={{ ...task(), status: 'completed_with_warnings', error: warning }} />);
    expect(screen.getByText(warning)).toBeInTheDocument();
    expect(screen.getByText(/Data Analyst.*HTTP 429/)).toBeInTheDocument();
    expect(screen.getByText('Скачать JSON')).toBeEnabled();
    expect(screen.queryByText('Одобрено Reviewer')).not.toBeInTheDocument();
  });
  it('preserves server task inputs and execution kind for direct links', () => {
    expect(task().input?.horizon_min).toBe(30);
    expect(task().execution_kind).toBe('csv');
    expect(result().provenance?.row_count).toBe(86400);
  });
  it('names actual CSV processing stages without claiming agent execution', () => {
    render(<AgentStatus task={task()} />);
    expect(screen.getByRole('heading', { name: 'Анализ CSV' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Подготовка данных' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Прогноз нагрузки' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'ML Engineer' })).not.toBeInTheDocument();
  });
  it('shows calculated checks and provenance without independent approval', () => {
    render(<FinalReport task={task()} result={result()} mode="live" />);
    expect(screen.getByText('data/traffic.csv')).toBeInTheDocument();
    expect(screen.getByText('last-value-v1')).toBeInTheDocument();
    expect(screen.getByText('Независимая проверка не запускалась')).toBeInTheDocument();
    expect(screen.queryByText('Одобрено Reviewer')).not.toBeInTheDocument();
    const check = screen.getByText('Сохранение суммарного спроса').parentElement!;
    expect(within(check).getByText('Пройдено')).toBeInTheDocument();
  });
  it('labels real observations without marking them synthetic', () => {
    render(<FinalReport task={task()} result={result(false)} mode="live" />);
    expect(screen.getAllByText(/Реальные измерения/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Синтетические данные/)).not.toBeInTheDocument();
  });
});

it('displays the computed transfer amount returned by the simulator', () => {
  render(
    <OptimizationResult
      simulation={{ transfers: [{ source_id: 'A', target_id: 'B', amount_mbps: 40 }] }}
    />,
  );
  expect(screen.getByText('40 Мбит/с')).toBeInTheDocument();
});

it('does not present a completed calculation warning as an execution failure', () => {
  const { container } = render(
    <FinalReport
      task={{ ...task(), status: 'completed_with_warnings', error: 'Residual demand' }}
      result={result()}
      mode="live"
    />,
  );
  expect(container.querySelector('.error-notice')).toBeNull();
  expect(screen.getByText('Residual demand')).toBeInTheDocument();
});

it('keeps unspecified source clock readings invariant across device timezones', () => {
  const { container } = render(
    <ForecastChart
      result={normalizeResult({
        provenance: { timezone: 'unspecified' },
        forecast: [
          {
            station_id: 'A',
            forecast_at: '2023-10-25T10:00:00',
            horizon_min: 30,
            predicted_load_pct: 47,
          },
        ],
      })}
      stationId="A"
      horizon={30}
      stations={['A']}
      onSelect={() => {}}
    />,
  );
  expect(container.querySelector('.forecast-summary time')).toHaveAttribute(
    'dateTime',
    '2023-10-25T10:00:00',
  );
  expect(container.querySelector('.forecast-summary time')).toHaveTextContent('10:00');
  expect(screen.getByText('Время источника; часовой пояс не указан')).toBeInTheDocument();
});
