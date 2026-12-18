import { useId } from 'react';
import { ChartNoAxesCombined } from 'lucide-react';
import { formatNumber, observationTime } from '../domain';
import type { TaskResult } from '../domain';
interface Props {
  result: TaskResult | null;
  stationId: string;
  horizon: number | null;
  stations: string[];
  onSelect: (id: string) => void;
}
const time = (stamp: number, unspecified: boolean) =>
  new Intl.DateTimeFormat('ru-RU', {
    hour: '2-digit',
    minute: '2-digit',
    timeZone: unspecified ? 'UTC' : undefined,
  }).format(stamp);
export function ForecastChart({ result, stationId, horizon, stations, onSelect }: Props) {
  const unspecified = result?.provenance?.timezone === 'unspecified';
  const parse = (stamp: string) => observationTime(stamp, unspecified);
  const gradient = useId().replace(/:/g, '');
  const history = (result?.history || [])
    .filter(
      (p) =>
        p.station_id === stationId &&
        Number.isFinite(p.load_pct) &&
        Number.isFinite(parse(p.timestamp)),
    )
    .map((p) => ({ x: parse(p.timestamp), y: p.load_pct! }))
    .sort((a, b) => a.x - b.x);
  const predictions = (result?.forecast || [])
    .filter(
      (p) =>
        p.station_id === stationId &&
        (horizon === null || p.horizon_min <= horizon) &&
        p.predicted_load_pct !== null,
    )
    .map((p) => ({
      x: parse(p.forecast_at),
      y: p.predicted_load_pct!,
    }))
    .filter((p) => Number.isFinite(p.x))
    .sort((a, b) => a.x - b.x);
  const forecast = [...new Map(predictions.map((p) => [p.x, p])).values()],
    all = [...history, ...forecast];
  const start = all.length ? Math.min(...all.map((p) => p.x)) : 0,
    end = all.length ? Math.max(...all.map((p) => p.x)) : 1;
  const maxY = Math.max(120, ...all.map((p) => p.y + 10)),
    x = (value: number) => 48 + ((value - start) / Math.max(end - start, 60000)) * 630,
    y = (value: number) => 218 - (value / maxY) * 170;
  const line = (points: { x: number; y: number }[]) =>
    points.map((p, i) => `${i ? 'L' : 'M'}${x(p.x).toFixed(2)},${y(p.y).toFixed(2)}`).join(' ');
  const forecastLine =
    history.length && forecast.length ? [history[history.length - 1], ...forecast] : forecast;
  const latest = forecast[forecast.length - 1];
  return (
    <section className="panel forecast-panel">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">
            {horizon === null ? 'ДОСТУПНЫЕ ГОРИЗОНТЫ' : `ГОРИЗОНТ +${horizon} МИН`}
          </div>
          <h2>История и прогноз</h2>
        </div>
        <select
          className="compact-select"
          aria-label="Станция графика"
          value={stationId}
          onChange={(e) => onSelect(e.target.value)}
          disabled={!stations.length}
        >
          {stations.length ? (
            stations.map((id) => <option key={id}>{id}</option>)
          ) : (
            <option value="">Нет станций</option>
          )}
        </select>
      </div>
      {!all.length ? (
        <div className="empty-visual">
          <ChartNoAxesCombined size={30} />
          <h3>Прогноз ещё не получен</h3>
          <p>Покажем значения нагрузки, когда модель вернёт результат.</p>
        </div>
      ) : (
        <>
          <div className="forecast-summary">
            <strong>
              {formatNumber(latest?.y)}
              <small>{latest ? '%' : ' '}</small>
            </strong>
            <span>
              Прогноз нагрузки {stationId}
              <br />
              <span className="muted">
                {latest ? (
                  <time
                    dateTime={
                      unspecified
                        ? new Date(latest.x).toISOString().replace('.000Z', '')
                        : new Date(latest.x).toISOString()
                    }
                    title={new Date(latest.x).toISOString()}
                  >
                    {new Intl.DateTimeFormat('ru-RU', {
                      timeZone: unspecified ? 'UTC' : undefined,
                      day: '2-digit',
                      month: 'short',
                      hour: '2-digit',
                      minute: '2-digit',
                    }).format(latest.x)}
                  </time>
                ) : (
                  'Нет точки выбранного горизонта'
                )}
              </span>
            </span>
          </div>
          <svg
            className="forecast-svg"
            viewBox="0 0 720 265"
            role="img"
            aria-label={`История и прогноз нагрузки ${stationId}. Порог риска 85 процентов. Прогноз ${formatNumber(latest?.y)} процентов.`}
          >
            <defs>
              <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#48d5d0" stopOpacity=".18" />
                <stop offset="100%" stopColor="#48d5d0" stopOpacity="0" />
              </linearGradient>
            </defs>
            {[0, 40, 80, 120]
              .filter((v) => v <= maxY)
              .map((value) => (
                <g key={value}>
                  <line x1="48" x2="690" y1={y(value)} y2={y(value)} className="chart-grid" />
                  <text x="33" y={y(value) + 4} textAnchor="end">
                    {value}
                  </text>
                </g>
              ))}
            <line x1="48" x2="690" y1={y(85)} y2={y(85)} className="chart-threshold" />
            <text x="684" y={y(85) - 7} textAnchor="end" className="threshold-label">
              85% · риск
            </text>
            {history.length > 0 && (
              <>
                <path
                  d={`${line(history)} L${x(history[history.length - 1].x)},218 L${x(history[0].x)},218 Z`}
                  fill={`url(#${gradient})`}
                />
                <path d={line(history)} className="history-line" />
              </>
            )}
            {forecast.length > 0 && (
              <>
                <path d={line(forecastLine)} className="forecast-line" />
                {forecast.map((p, i) => (
                  <circle key={i} cx={x(p.x)} cy={y(p.y)} r="4" className="forecast-point" />
                ))}
              </>
            )}
            {[0, 1, 2, 3, 4].map((tick) => (
              <text key={tick} x={48 + tick * 157.5} y="247" textAnchor="middle">
                {time(start + ((end - start) * tick) / 4, unspecified)}
              </text>
            ))}
          </svg>
          <div className="chart-legend">
            <span>
              <i className="line-key history" />
              История
            </span>
            <span>
              <i className="line-key prediction" />
              Прогноз
            </span>
            <span className="muted">Нагрузка, %</span>
          </div>
        </>
      )}
      {unspecified && <p className="panel-note">Время источника; часовой пояс не указан</p>}
      {!history.length && (
        <p className="panel-note">
          История трафика не передана. Показаны только полученные точки прогноза.
        </p>
      )}
    </section>
  );
}
