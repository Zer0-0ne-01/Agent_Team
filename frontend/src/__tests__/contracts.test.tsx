import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ForecastChart } from '../components/ForecastChart';
import { FinalReport } from '../components/FinalReport';
import { normalizeResult } from '../domain';

describe('ML endpoint contract', () => {
  it('uses forecast_at as the target instant without adding the horizon again', () => {
    const { container } = render(
      <ForecastChart
        result={{
          metrics: {},
          forecast: [
            {
              station_id: 'BS_01',
              forecast_at: '2026-01-31T00:15:00Z',
              horizon_min: 15,
              predicted_demand_mbps: 480.5,
              predicted_load_pct: 96.1,
            },
          ],
        }}
        stationId="BS_01"
        horizon={15}
        stations={['BS_01']}
        onSelect={() => {}}
      />,
    );
    expect(container.querySelector('.forecast-summary time')).toHaveAttribute(
      'dateTime',
      '2026-01-31T00:15:00.000Z',
    );
  });
  it('preserves supplied valid history without converting missing load to zero', () => {
    const result = normalizeResult({
      metrics: {},
      forecast: [],
      history: [
        { station_id: 'BS_01', timestamp: '2026-01-31T00:00:00Z', load_pct: 0 },
        { station_id: 'BS_01', timestamp: '2026-01-31T00:05:00Z', load_pct: 80 },
        { station_id: 'BS_01', timestamp: 'not-a-date', load_pct: 90 },
        { station_id: 'BS_01', timestamp: '2026-01-31T00:10:00Z', load_pct: null },
      ],
    });
    expect(result.history).toEqual([
      { station_id: 'BS_01', timestamp: '2026-01-31T00:00:00Z', load_pct: 0 },
      { station_id: 'BS_01', timestamp: '2026-01-31T00:05:00Z', load_pct: 80 },
    ]);
    expect(normalizeResult({}).history).toBeUndefined();
  });
  it('rejects invalid horizons in partial endpoint responses', () => {
    const point = {
      station_id: 'BS_01',
      forecast_at: '2026-01-31T00:15:00Z',
      predicted_load_pct: 96.1,
    };
    expect(
      normalizeResult({
        forecast: [
          { ...point, horizon_min: 0 },
          { ...point, horizon_min: -15 },
          { ...point, horizon_min: 15 },
        ],
      }).forecast,
    ).toHaveLength(1);
  });
});

describe('measured model metrics', () => {
  it('formats the scalar metrics emitted by ml.agent with their actual units', () => {
    render(
      <FinalReport
        task={null}
        mode="live"
        result={{
          forecast: [],
          metrics: {
            overload_recall: 0.88725,
            overload_precision: 0.884919,
            mae_mbps: 16.707392,
            baseline_test_mae_mbps: 23.618446,
          },
        }}
      />,
    );
    expect(
      within(screen.getByText('Recall перегрузок').parentElement!).getByText('88,7%'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByText('Precision перегрузок').parentElement!).getByText('88,5%'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByText('MAE спроса, Мбит/с').parentElement!).getByText('16,71'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByText('MAE baseline на тесте, Мбит/с').parentElement!).getByText('23,62'),
    ).toBeInTheDocument();
  });
  it('keeps zero accuracy valid and rejects ratios outside zero to one', () => {
    render(
      <FinalReport
        task={null}
        mode="live"
        result={{ forecast: [], metrics: { recall: 0, precision: 1.2, overload_recall: -0.1 } }}
      />,
    );
    const recall = screen.getAllByText('Recall перегрузок');
    expect(within(recall[0].parentElement!).getByText('0%')).toBeInTheDocument();
    expect(
      within(screen.getByText('Precision перегрузок').parentElement!).getByText('—'),
    ).toBeInTheDocument();
    expect(within(recall[1].parentElement!).getByText('—')).toBeInTheDocument();
  });
});
