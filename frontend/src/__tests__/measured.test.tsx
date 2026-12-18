import { render } from '@testing-library/react';
import { expect, it } from 'vitest';
import { MeasuredChart } from '../components/MeasuredChart';

it.each([true, false])('retains chart styling and respects missing slots (city=%s)', (city) => {
  const last = city ? 191 : 47;
  const station_id = 'A';
  const { container } = render(
    <MeasuredChart
      city={city}
      selected={station_id}
      onSelect={() => {}}
      result={{
        metrics: {},
        network: { links: [], stations: [{ station_id, x: 0, y: 0, capacity_mbps: null }] },
        history: [last - 3, last - 2, last].map((slot) => ({
          slot,
          station_id,
          timestamp: String(slot),
          load_pct: city ? null : 20,
          volume_mb: city ? 1 : null,
        })),
        forecast: [
          {
            station_id,
            forecast_at: '00:00',
            horizon_min: city ? 60 : 30,
            predicted_demand_mbps: null,
            predicted_load_pct: city ? null : 17,
            predicted_volume_mb: city ? 1.65 : null,
          },
        ],
      }}
    />,
  );
  expect(container.querySelectorAll('.history-line')).toHaveLength(2);
  expect(container.querySelectorAll('.chart-threshold')).toHaveLength(city ? 0 : 1);
  for (const selector of [
    'linearGradient',
    '.forecast-line',
    '.forecast-point',
    '.line-key.history',
    '.line-key.prediction',
  ])
    expect(container.querySelector(selector)).toBeTruthy();
  expect(container.querySelector('.forecast-summary strong')?.textContent).toBe(
    city ? '1,65МБ' : '17%',
  );
});
