import { Check, CircleAlert, Download, FileText, ShieldCheck, X } from 'lucide-react';
import { DataProvenance } from './DataProvenance';
import { CodeDiff } from './CodeDiff';
import { OptimizationResult } from './OptimizationResult';
import { object, strings, taskHref, statusLabel, sourceLabel } from '../domain';
import type { Mode, Task, TaskResult } from '../domain';
import { formatMetric, metricLabel } from '../metrics';
const checkLabels: Record<string, string> = {
  review_source: 'Состав и значения исходного среза',
  review_forecast: 'Горизонт, единицы и порог прогноза',
  review_metrics: 'Повторный расчёт MAE и RMSE',
  review_constraints: 'Допустимость перераспределения',
  demand_conservation: 'Сохранение суммарного спроса',
  capacity_limits: 'Ограничения ёмкости и связей',
  unavailable_stations: 'Исключение недоступных станций',
  temporal_split: 'Разбиение без утечки данных',
};
export function FinalReport({
  result,
  mode,
  task,
}: {
  result: TaskResult | null;
  mode: Mode;
  task: Task | null;
}) {
  const computed = task?.execution_kind === 'csv';
  const analysis = object(result?.analysis),
    review = object(result?.review),
    evidence = object(review.evidence),
    checks = object(evidence.checks),
    required = strings(evidence.required_checks);
  const independent =
    evidence.independent === true &&
    Object.values(checks).every((value) => value === true) &&
    required.length > 0 &&
    required.every((check) => checks[check] === true);
  const verdict =
    review.status === 'approved' && (!independent || task?.status !== 'completed')
      ? 'changes_requested'
      : review.status;
  const issues = Array.isArray(review.issues) ? review.issues : [],
    metrics = Object.entries(result?.metrics || {});
  const reviewNames: Record<string, string> = {
    approved: 'Одобрено Reviewer',
    computed: 'Расчёт выполнен',
    changes_requested: 'Нужны исправления',
    rejected: 'Отклонено Reviewer',
  };
  function download() {
    const url = URL.createObjectURL(
      new Blob(
        [
          JSON.stringify(
            {
              mode,
              synthetic_data: mode === 'demo' ? true : (result?.provenance?.synthetic_data ?? null),
              task,
              result,
            },
            null,
            2,
          ),
        ],
        {
          type: 'application/json',
        },
      ),
    );
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `report-${task?.task_id || 'task'}.json`;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <div className="report">
      <div className="page-heading">
        <div>
          <div className="eyebrow">РЕЗУЛЬТАТ РАБОТЫ КОМАНДЫ</div>
          <h1>Итоговый отчёт</h1>
          <p>
            {task
              ? `${task.task_id} · ${statusLabel(task.status)}`
              : 'Выберите задачу для просмотра отчёта'}
          </p>
        </div>
        <button className="button secondary" onClick={download} disabled={!task}>
          <Download size={16} />
          Скачать JSON
        </button>
      </div>
      {mode === 'demo' && (
        <div className="notice demo-notice">
          <CircleAlert size={18} />
          <span>
            <strong>Демонстрационный отчёт.</strong> Агенты не запускались. Все данные
            синтетические, метрики иллюстративные.
          </span>
        </div>
      )}
      {task?.error && (
        <div
          className={`notice ${task.status === 'completed_with_warnings' ? 'network-warning' : 'error-notice'}`}
          role={task.status === 'completed_with_warnings' ? 'status' : 'alert'}
        >
          <CircleAlert size={18} />
          <span>{task.error}</span>
        </div>
      )}
      {Array.isArray(analysis.llm_attempts) && analysis.llm_attempts.length > 0 && (
        <details className="panel">
          <summary>ИИ · попытки и проверка ответов</summary>
          {analysis.llm_attempts.map((item, index) => {
            const attempt = object(item);
            return <p key={index} className="panel-note">
              {String(attempt.role)} · {String(attempt.model)} · HTTP {String(attempt.http ?? '—')} · {String(attempt.outcome)} · {String(attempt.elapsed_ms)} мс
            </p>;
          })}
        </details>
      )}
      <DataProvenance result={result} mode={mode} />
      <div className="report-top">
        <section className="panel">
          <div className="panel-heading">
            <div>
              <div className="eyebrow">{computed ? 'АНАЛИЗ CSV' : 'DATA ANALYST'}</div>
              <h2>Выводы анализа</h2>
            </div>
            <FileText size={19} />
          </div>
          <p className="report-summary">
            {typeof analysis.summary === 'string'
              ? analysis.summary
              : 'Выводы анализа ещё не получены.'}
          </p>
          {Array.isArray(analysis.llm_attempts) && (
            <p className="panel-note">Рекомендации ИИ требуют проверки. Числа берите из локальных расчётов.</p>
          )}
          {strings(analysis.findings).length > 0 && (
            <ul className="findings">
              {strings(analysis.findings).map((text, index) => (
                <li key={index}>
                  <span>{String(index + 1).padStart(2, '0')}</span>
                  {text}
                </li>
              ))}
            </ul>
          )}
          {strings(analysis.risks).length > 0 && <h3>Ограничения и предупреждения</h3>}
          {strings(analysis.risks).map((risk, index) => (
            <p key={index} className="report-limitation">
              <CircleAlert size={15} />
              {risk}
            </p>
          ))}
        </section>
        <section className="panel">
          <div className="panel-heading">
            <div>
              <div className="eyebrow">{computed ? 'ПРОВЕРКИ РАСЧЁТА' : 'QUALITY GATE'}</div>
              <h2>Проверка результата</h2>
            </div>
            <ShieldCheck size={20} />
          </div>
          <span
            className={`review-verdict ${verdict === 'approved' ? 'approved' : 'pending'}`}
          >
            {reviewNames[String(verdict)] || 'Вердикт ещё не получен'}
          </span>
          <p className="report-summary">
            {typeof review.summary === 'string'
              ? review.summary
              : 'Runner и Reviewer передадут результаты по завершении этапа.'}
          </p>
          {!independent && (
            <p className="panel-note">
              {computed ? 'Независимая проверка не запускалась' : 'Нет данных независимой проверки'}
            </p>
          )}
          {Object.entries(checks).map(([name, value]) => (
            <div className="check-row" key={name}>
              {value === true ? (
                <Check size={16} className="text-normal" />
              ) : value === false ? (
                <X size={16} className="text-overload" />
              ) : (
                <CircleAlert size={16} />
              )}
              <span>{checkLabels[name] || name}</span>
              <small>
                {value === true ? 'Пройдено' : value === false ? 'Ошибка' : 'Неизвестно'}
              </small>
            </div>
          ))}
          {issues.map((issue, index) => (
            <div className="inline-warning" key={index}>
              <CircleAlert size={15} />
              <span>{typeof issue === 'string' ? issue : JSON.stringify(issue)}</span>
            </div>
          ))}
          {Object.keys(evidence).length > 0 && (
            <details className="evidence">
              <summary>Доказательства проверки</summary>
              <pre>{JSON.stringify(evidence, null, 2)}</pre>
            </details>
          )}
        </section>
      </div>
      <section className="panel metrics-panel">
        <div className="panel-heading">
          <div>
            <div className="eyebrow">
              {mode === 'demo' ? 'ИЛЛЮСТРАТИВНЫЕ ЗНАЧЕНИЯ' : 'ЗНАЧЕНИЯ ИЗ BACKEND'}
            </div>
            <h2>Метрики модели</h2>
          </div>
          <span className="quiet-badge">{mode === 'demo' ? 'DEMO' : 'API'}</span>
        </div>
        {metrics.length ? (
          <div className="metric-grid">
            {metrics.map(([key, value]) => (
              <div key={key}>
                <span>{metricLabel(key)}</span>
                <strong>{formatMetric(key, value)}</strong>
              </div>
            ))}
          </div>
        ) : (
          <p className="panel-note">
            Метрики ещё не переданы. Целевые показатели ТЗ не заменяют фактический результат.
          </p>
        )}
      </section>
      <OptimizationResult
        simulation={result?.simulation}
        unavailableReason={
          typeof result?.provenance?.simulation_unavailable_reason === 'string'
            ? result.provenance.simulation_unavailable_reason
            : undefined
        }
      />
      {computed && !result?.diff ? (
        <p className="panel-note">Расчёт выполнен существующими алгоритмами. Изменений кода нет.</p>
      ) : (
        <CodeDiff diff={result?.diff} />
      )}
      {strings(analysis.plan).length > 0 && (
        <details className="panel evidence">
          <summary>План Analyst и критерии приёмки</summary>
          <ol>
            {strings(analysis.plan).map((step, index) => (
              <li key={index}>{step}</li>
            ))}
          </ol>
          <ul>
            {strings(analysis.acceptance_criteria).map((criterion, index) => (
              <li key={index}>{criterion}</li>
            ))}
          </ul>
        </details>
      )}
      {task && (
        <footer className="report-footer">
          <span>{sourceLabel(result, mode)} · Упрощённая модель сети</span>
          <a href={taskHref(mode, task.task_id)}>Вернуться к задаче →</a>
        </footer>
      )}
    </div>
  );
}
