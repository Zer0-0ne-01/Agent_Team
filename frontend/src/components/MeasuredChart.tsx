import { useId } from 'react';
import { Radio } from 'lucide-react';
import { formatNumber, type TaskResult } from '../domain';

interface Props {
  result: TaskResult;
  selected: string;
  city: boolean;
  onSelect: (id: string) => void;
}

export function MeasuredChart({ result, selected, city, onSelect }: Props) {
  const peak = Math.max(0.01, ...result.forecast.map(p => p.predicted_volume_mb ?? 0));
  const gradient = useId();
  const stations = result.network?.stations || [];
  const forecast = result.forecast.find((p) => p.station_id === selected);
  if (!forecast || !stations.length) return <p role="status">Ожидаем результат измерений</p>;
  const series = (result.history || []).filter((p) => p.station_id === selected);
  const value = city ? forecast.predicted_volume_mb : forecast.predicted_load_pct;
  const unit = city ? 'МБ' : '%';
  const last = city ? 191 : 47;
  const step = city ? 60 : 30;
  const end = last + forecast.horizon_min / step;
  const points = series.map((p) => ({ t: p.slot!, v: (city ? p.volume_mb : p.load_pct)! }));
  const segments: (typeof points)[] = [];
  for (const point of points) {
    const group = segments[segments.length - 1];
    if (group && group[group.length - 1].t + 1 === point.t) group.push(point);
    else segments.push([point]);
  }
  const isolated = new Set(segments.filter((g) => g.length === 1).map((g) => g[0].t));
  const tail = points[points.length - 1];
  const max = city ? Math.max(0.01, ...points.map((p) => p.v), value ?? 0) * 1.08 : 100;
  const x = (t: number) => 60 + (600 * (t - last + 23)) / (end - last + 23);
  const y = (v: number) => 218 - (190 * v) / max;
  function position(a: number, axis: 'x' | 'y') {
    const values = stations.map((s) => s[axis]!);
    const low = Math.min(...values);
    return (a - low) / (Math.max(...values) - low || 1);
  }
  return (
    <div className="network-grid">
      <section className="panel network-panel">
        <div className="panel-heading">
          <div>
            <div className="eyebrow">{city ? 'CITY' : 'NETDATA'}</div>
            <h2>{city ? 'Относительное положение станций' : 'Прогноз использования PRB'}</h2>
          </div>
          <span className="quiet-badge">
            <Radio size={14} />
            {stations.length}
          </span>
        </div>
        <p className="panel-note">
          {city
            ? 'Данные topology.csv. Линии переключений отсутствуют. Чем ярче точка, тем больше прогноз трафика в МБ.'
            : 'Условная сетка без геопривязки и связей. Порог риска выше 85%.'}
        </p>
        <svg
          viewBox="0 0 640 360"
          width="100%"
          aria-label={city ? 'Относительные координаты' : 'Ячейки 4G'}
        >
          {stations.map((s, i) => {
            const f = result.forecast.find((p) => p.station_id === s.station_id);
            const active = s.station_id === selected;
            const px = city ? 20 + 600 * position(s.x!, 'x') : 32 + (i % 10) * 64;
            const py = city ? 340 - 320 * position(s.y!, 'y') : 30 + Math.floor(i / 10) * 60;
            return (
              <g
                className={`station ${f?.risk ? 'risk' : 'normal'} ${active ? 'selected' : ''}`}
                key={s.station_id}
                tabIndex={0}
                role="button"
                aria-label={s.station_id}
                onClick={() => onSelect(s.station_id)}
                style={{ cursor: 'pointer' }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') onSelect(s.station_id);
                }}
              >
                <title>
                  {s.station_id} ·{' '}
                  {formatNumber(city ? f?.predicted_volume_mb : f?.predicted_load_pct, 2)} {unit}
                </title>
                <circle
                  cx={px}
                  cy={py}
                  r={city ? 7 : 23}
                  fill="var(--station-color)"
                  fillOpacity={city ? 0.25 + 0.75 * Math.sqrt((f?.predicted_volume_mb ?? 0) / peak) : 1}
                  stroke={active ? 'white' : '#16171b'}
                  strokeWidth={2}
                />
                {!city && (
                  <text x={px} y={py + 5} textAnchor="middle" fontSize="14">
                    {formatNumber(f?.predicted_load_pct, 1)}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
        <p className="panel-note">
          {city
            ? 'Близость точек не означает доступность переноса трафика.'
            : 'Условная сетка без географической привязки. Топология отсутствует.'}
        </p>
      </section>
      <section className="panel forecast-panel">
        <div className="panel-heading">
          <div>
            <div className="eyebrow">ГОРИЗОНТ +{forecast.horizon_min} МИН</div>
            <h2>История и прогноз</h2>
          </div>
          <select
            className="compact-select"
            aria-label="Станция графика"
            value={selected}
            onChange={(e) => onSelect(e.target.value)}
          >
            {stations.map((s) => (
              <option key={s.station_id}>{s.station_id}</option>
            ))}
          </select>
        </div>
        <div className="forecast-summary">
          <strong>
            {formatNumber(value, 2)}
            <small>{unit}</small>
          </strong>
          <span>
            {selected}
            <br />
            <span className="muted">
              {city
                ? forecast.forecast_at.replace('T', ' ')
                : forecast.forecast_at + ' следующего дня'}
            </span>
          </span>
        </div>
        <svg
          viewBox="0 0 720 265"
          width="100%"
          className="forecast-svg"
          aria-label="Измерения и прогноз"
        >
          <defs>
            <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#48d5d0" stopOpacity=".18" />
              <stop offset="100%" stopColor="#48d5d0" stopOpacity="0" />
            </linearGradient>
          </defs>
          {[0, 0.5, 1].map((k) => (
            <g key={k}>
              <line className="chart-grid" x1="60" x2="660" y1={y(max * k)} y2={y(max * k)} />
              <text x="54" y={y(max * k) + 4} textAnchor="end">
                {formatNumber(max * k, 1)}
              </text>
            </g>
          ))}
          {!city && <line className="chart-threshold" x1="60" x2="660" y1={y(85)} y2={y(85)} />}
          {!city && (
            <text x="654" y={y(85) - 7} textAnchor="end" className="threshold-label">
              85% · риск
            </text>
          )}
          {segments.map((group) => {
            const first = group[0],
              tail = group[group.length - 1];
            const path = group.map(({ t, v }, i) => `${i ? 'L' : 'M'}${x(t)},${y(v)}`).join(' ');
            return (
              <g key={first.t}>
                <path
                  d={`${path} L${x(tail.t)},218 L${x(first.t)},218 Z`}
                  fill={`url(#${gradient})`}
                />
                <path d={path} className="history-line" />
              </g>
            );
          })}
          {points.map((p, i) => (
            <circle
              key={p.t}
              cx={x(p.t)}
              cy={y(p.v)}
              r={isolated.has(p.t) ? 3 : 6}
              fill={isolated.has(p.t) ? '#48d5d0' : 'transparent'}
            >
              <title>
                {series[i].timestamp} · {formatNumber(p.v, 2)} {unit}
              </title>
            </circle>
          ))}
          {value != null && (
            <>
              {tail?.t === last && (
                <path
                  className="forecast-line"
                  d={`M${x(last)},${y(tail.v)} L${x(end)},${y(value)}`}
                />
              )}
              <circle cx={x(end)} cy={y(value)} r="4" className="forecast-point" />
            </>
          )}
          {[last - 23, last - 17, last - 11, last - 5, end].map((t) => (
            <text key={t} x={x(t)} y="247" textAnchor="middle">
              {new Date(t * step * 60000).toISOString().slice(11, 16)}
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
          <span className="muted">
            {city ? 'Объём' : 'Нагрузка'}, {unit}
          </span>
        </div>
        <p className="panel-note">
          Разрывы соответствуют пропускам измерений.{' '}
          {city ? 'Объём HTTP за час, GMT+8.' : 'Время источника без часового пояса.'}
        </p>
      </section>
    </div>
  );
}
