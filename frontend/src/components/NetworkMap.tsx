import { useId } from 'react';
import { Radio, ArrowUpRight } from 'lucide-react';
import { formatNumber, riskLabels } from '../domain';
import type { Link, StationView } from '../domain';
interface Props {
  pending?: boolean;
  stress?: boolean;
  real?: boolean;
  stations: StationView[];
  links: Link[];
  selected: string;
  onSelect: (id: string) => void;
}
export function NetworkMap({ real, stress, pending, stations, links, selected, onSelect }: Props) {
  const pattern = useId().replace(/:/g, ''),
    chosen = stations.find((s) => s.station_id === selected);
  const xs = stations.map((s) => s.x).filter((v): v is number => v !== null),
    ys = stations.map((s) => s.y).filter((v): v is number => v !== null);
  const minX = Math.min(...xs),
    maxX = Math.max(...xs),
    minY = Math.min(...ys),
    maxY = Math.max(...ys);
  const columns = Math.max(1, Math.min(stations.length, 5));
  const rowCount = Math.ceil(stations.length / columns);
  const canvasHeight = (xs.length && ys.length) || rowCount <= 4 ? 330 : 120 + (rowCount - 1) * 80;
  const sortedStations = [...stations].sort((a, b) => a.station_id.localeCompare(b.station_id, 'en'));
  const positions = new Map(
    sortedStations.map((station, i) => [
      station.station_id,
      {
        x:
          station.x !== null && maxX > minX
            ? 65 + ((station.x - minX) / (maxX - minX)) * 620
            : columns === 1
              ? 375
              : 65 + ((i % columns) / (columns - 1)) * 620,
        y:
          station.y !== null && maxY > minY
            ? 60 + ((station.y - minY) / (maxY - minY)) * 210
            : rowCount === 1
              ? 165
              : 60 + (Math.floor(i / columns) / (rowCount - 1)) * (canvasHeight - 120),
      },
    ]),
  );
  return (
    <section className="panel network-panel">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">СОСТОЯНИЕ СТАНЦИЙ</div>
          <h2>
            {stress ? 'Модельное кольцо LTE' : real ? 'Секторы без геопривязки' : 'Топология сети'}
          </h2>
        </div>
        <span className="quiet-badge">
          <Radio size={13} />
          {stations.length} {real ? 'секторов' : 'станций'}
        </span>
      </div>
      {pending && stations.every((s) => s.level === 'unknown') ? (
        <div className="empty-visual" role="status">
          <Radio size={30} />
          <h3>Рассчитываем нагрузку</h3>
          <p>Цвета появятся после получения прогноза.</p>
        </div>
      ) : !stations.length ? (
        <div className="empty-visual">
          <Radio size={30} />
          <h3>Схема пока недоступна</h3>
          <p>Станции появятся после получения данных сценария.</p>
        </div>
      ) : (
        <>
          <div className={`network-canvas ${canvasHeight > 330 ? 'is-large' : ''}`}>
            <span className="map-caption">
              УСЛОВНАЯ СХЕМА <span> / </span> НЕ ГЕОГРАФИЧЕСКАЯ КАРТА
            </span>
            <svg
              viewBox={`0 0 780 ${canvasHeight}`}
              aria-label="Схема базовых станций и переданных связей"
            >
              <defs>
                <pattern id={pattern} width="24" height="24" patternUnits="userSpaceOnUse">
                  <circle cx="1" cy="1" r=".65" fill="#34373d" />
                </pattern>
              </defs>
              <rect width="780" height={canvasHeight} fill={`url(#${pattern})`} />
              <path
                className="map-district"
                d="M0 190 135 160 295 180 410 75 550 95 780 10M110 330 230 215 210 0M440 330 510 210 710 190 780 220"
              />
              {links.map((link, index) => {
                const a = positions.get(link.source_id),
                  b = positions.get(link.target_id);
                if (!a || !b) return null;
                return (
                  <g key={index}>
                    <line
                      x1={a.x}
                      y1={a.y}
                      x2={b.x}
                      y2={b.y}
                      className={
                        link.source_id === selected || link.target_id === selected
                          ? 'network-link selected'
                          : 'network-link'
                      }
                    />
                    <title>
                      {link.source_id} → {link.target_id}: {formatNumber(link.max_transfer_mbps)}{' '}
                      Мбит/с
                    </title>
                  </g>
                );
              })}
              {stations.map((station) => {
                const p = positions.get(station.station_id)!;
                return (
                  <g
                    key={station.station_id}
                    className={`station ${station.level} ${selected === station.station_id ? 'selected' : ''}`}
                    role="button"
                    tabIndex={0}
                    aria-pressed={selected === station.station_id}
                    aria-label={`Станция ${station.station_id}: ${riskLabels[station.level]}, ${station.load === null ? 'нагрузка неизвестна' : `${formatNumber(station.load)} процентов`}`}
                    onClick={() => onSelect(station.station_id)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' || event.key === ' ') {
                        event.preventDefault();
                        onSelect(station.station_id);
                      }
                    }}
                  >
                    <circle className="station-halo" cx={p.x} cy={p.y} r="26" />
                    <circle className="station-ring" cx={p.x} cy={p.y} r="17" />
                    <circle className="station-core" cx={p.x} cy={p.y} r="5" />
                    <text className="station-name" x={p.x} y={p.y + 39} textAnchor="middle">
                      {station.station_id}
                    </text>
                    <text className="station-load" x={p.x + 25} y={p.y + 4}>
                      {station.level === 'offline'
                        ? 'OFF'
                        : station.load === null
                          ? '—'
                          : `${formatNumber(station.load)}%`}
                    </text>
                  </g>
                );
              })}
            </svg>
            {!links.length && (
              <p className="map-no-links">
                {real && !stress ? 'Источник не содержит топологии' : 'Связи не переданы backend'}
              </p>
            )}
          </div>
          <div className="map-legend">
            {(['normal', 'risk', 'overload', 'offline', 'unknown'] as const).map((level) => (
              <span key={level}>
                <i className={`legend-dot ${level}`} />
                {riskLabels[level]}
              </span>
            ))}
          </div>
          {chosen && (
            <div className="station-details">
              <span className="station-avatar">
                <Radio size={19} />
              </span>
              <div>
                <strong>{chosen.station_id}</strong>
                <span className={`text-${chosen.level}`}>{riskLabels[chosen.level]}</span>
              </div>
              <div className="station-numbers">
                <span>
                  Нагрузка
                  <strong>
                    {formatNumber(chosen.load)}
                    {chosen.load !== null ? '%' : ''}
                  </strong>
                </span>
                <span>
                  Спрос
                  <strong>
                    {formatNumber(chosen.demand)} <small>Мбит/с</small>
                  </strong>
                </span>
                <span>
                  Ёмкость
                  <strong>
                    {formatNumber(chosen.capacity_mbps)} <small>Мбит/с</small>
                  </strong>
                </span>
              </div>
              <ArrowUpRight size={16} className="muted" />
            </div>
          )}
        </>
      )}
    </section>
  );
}
