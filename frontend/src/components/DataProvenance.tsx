import { Database } from 'lucide-react';
import { formatNumber, sourceLabel, observationTime } from '../domain';
import type { Mode, TaskResult } from '../domain';

export function DataProvenance({ result, mode }: { result: TaskResult | null; mode: Mode }) {
  const data = result?.provenance;
  if (!data) return null;
  const unspecified = data.timezone === 'unspecified';
  const observed =
    typeof data.observation_at === 'string'
      ? observationTime(data.observation_at, unspecified)
      : NaN;
  return (
    <section className="panel data-provenance" aria-label="Источник расчёта">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">{mode === 'demo' ? 'Demo' : data.synthetic_data === false ? 'Real Data' : data.synthetic_data === true ? 'Synthetic' : 'РАСЧЁТ ПО ДАННЫМ'}</div>
          <h2>{sourceLabel(result, mode)}</h2>
        </div>
        <Database size={19} />
      </div>
      {typeof data.measurement === 'string' && <p className="panel-note">{data.measurement}</p>}
      <div className="provenance-fields">
        <div>
          <span>Источник</span>
          <strong>{String(data.source || 'Не указан')}</strong>
        </div>
        <div>
          <span>Метод прогноза</span>
          <strong>{String(data.method || 'Не указан')}</strong>
        </div>
        <div>
          <span>Наблюдений в архиве</span>
          <strong>{formatNumber(data.row_count)}</strong>
        </div>
        <div>
          <span>Срез наблюдений</span>
          <strong>
            {data.source === 'Performance_4G_Weekday.csv' ? String(data.observation_at) : Number.isFinite(observed)
              ? new Date(observed).toLocaleString('ru-RU', {
                  timeZone: unspecified ? 'UTC' : undefined,
                })
              : 'Не указан'}
          </strong>
        </div>
      </div>
      {typeof data.simulation_assumption === 'string' && (
        <p className="panel-note">{data.simulation_assumption}</p>
      )}
      {typeof data.limitation === 'string' && <p className="panel-note">{data.limitation}</p>}
      {typeof data.citation === 'string' && <p className="panel-note">{data.citation}</p>}
      {typeof data.source_url === 'string' && data.source_url.startsWith('https://') && (
        <p className="panel-note">
          <a href={data.source_url} target="_blank" rel="noreferrer">
            Первоисточник данных
          </a>
        </p>
      )}
      {typeof data.dataset_sha256 === 'string' && (
        <details className="evidence">
          <summary>Версия исходных данных</summary>
          <pre>SHA-256: {data.dataset_sha256}</pre>
        </details>
      )}
    </section>
  );
}
