import { ArrowDownRight, ArrowUpRight, ArrowRight, CircleAlert } from 'lucide-react';
import { formatNumber, numberValue, object, reduction, rows, strings } from '../domain';
import type { Data } from '../domain';
export function OptimizationResult({
  simulation,
  unavailableReason,
}: {
  simulation: Data | null | undefined;
  unavailableReason?: string;
}) {
  const comparison = object(simulation?.comparison),
    before = object(comparison.baseline),
    after = object(comparison.optimized);
  const baseline = numberValue(before.overloaded_station_minutes),
    optimized = numberValue(after.overloaded_station_minutes),
    improvement = reduction(baseline, optimized);
  const max = Math.max(baseline || 0, optimized || 0, 1),
    transfers = rows(simulation?.transfers),
    warnings = strings(simulation?.warnings);
  return (
    <section className="panel optimization-panel">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">ЭФФЕКТ В СИМУЛЯЦИИ</div>
          <h2>До и после оптимизации</h2>
        </div>
        {improvement !== null && (
          <span className={`delta ${improvement >= 0 ? 'positive' : 'negative'}`}>
            {improvement >= 0 ? <ArrowDownRight size={15} /> : <ArrowUpRight size={15} />}{' '}
            {formatNumber(Math.abs(improvement), 1)}%
          </span>
        )}
      </div>
      {!simulation ? (
        <div className="empty-visual short">
          <ArrowRight size={26} />
          <h3>
            {unavailableReason
              ? 'Симуляция недоступна для источника'
              : 'Ожидаем результат симулятора'}
          </h3>
          <p>{unavailableReason || 'Сравнение появится после фактического расчёта.'}</p>
        </div>
      ) : (
        <>
          <div className="comparison-label">
            Перегрузка <span>станция·минуты</span>
          </div>
          <div className="comparison-bars">
            <div>
              <span>До</span>
              <div className="bar-track">
                <i
                  className="bar-before"
                  style={{
                    width: baseline === null ? '0%' : `${(Math.max(0, baseline) / max) * 100}%`,
                  }}
                />
              </div>
              <strong>{formatNumber(baseline)}</strong>
            </div>
            <div>
              <span>После</span>
              <div className="bar-track">
                <i
                  className="bar-after"
                  style={{
                    width: optimized === null ? '0%' : `${(Math.max(0, optimized) / max) * 100}%`,
                  }}
                />
              </div>
              <strong>{formatNumber(optimized)}</strong>
            </div>
          </div>
          {baseline === 0 && (
            <p className="panel-note">Неприменимо: до оптимизации перегрузок не было</p>
          )}
          <div className="unmet-row">
            <div>
              <span>Необслуженный спрос</span>
              <small>За весь интервал, Мбит</small>
            </div>
            <strong>
              {formatNumber(before.unmet_demand_megabits)} <ArrowRight size={15} />{' '}
              <span>{formatNumber(after.unmet_demand_megabits)}</span>
            </strong>
          </div>
          <div className="transfers-heading">
            <span>Переносы спроса</span>
            <span>{transfers.length} операций</span>
          </div>
          {transfers.length ? (
            <div className="transfers">
              {transfers.slice(-3).map((transfer, index) => (
                <div key={index}>
                  <span className="transfer-icon">
                    <ArrowUpRight size={14} />
                  </span>
                  <strong>{String(transfer.source_id || '—')}</strong>
                  <ArrowRight size={13} />
                  <strong>{String(transfer.target_id || '—')}</strong>
                  <span>{formatNumber(transfer.mbps ?? transfer.amount_mbps, 1)} Мбит/с</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="panel-note">Переносы не выполнялись или не переданы в результате.</p>
          )}
          {warnings.map((warning, i) => (
            <div className="inline-warning" key={i}>
              <CircleAlert size={16} />
              <span>{warning}</span>
            </div>
          ))}
        </>
      )}
    </section>
  );
}
