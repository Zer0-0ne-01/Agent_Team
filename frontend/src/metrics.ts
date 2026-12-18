import { formatNumber, numberValue } from './domain';

const labels: Record<string, string> = {
  recall: 'Recall перегрузок',
  risk_f1: 'F1 риска >85%',
  risk_precision: 'Precision риска >85%',
  risk_recall: 'Recall риска >85%',
  precision: 'Precision перегрузок',
  overload_recall: 'Recall перегрузок',
  overload_precision: 'Precision перегрузок',
  mae_mb: 'MAE объёма, МБ',
  rmse_mb: 'RMSE объёма, МБ',
  mae_load_pct: 'MAE нагрузки, п.п.',
  rmse_load_pct: 'RMSE нагрузки, п.п.',
  actual_high: 'Измерения выше 85%',
  predicted_high: 'Прогнозы выше 85%',
  true_positive: 'Верно выявленные превышения 85%',
  baseline_mae_load_pct: 'MAE baseline, п.п.',
  mae_mbps: 'MAE спроса, Мбит/с',
  rmse_mbps: 'RMSE спроса, Мбит/с',
  baseline_test_mae_mbps: 'MAE baseline на тесте, Мбит/с',
  validation_candidate_mae_mbps: 'MAE модели на валидации, Мбит/с',
  validation_baseline_mae_mbps: 'MAE baseline на валидации, Мбит/с',
  warning_threshold_load_pct: 'Порог предупреждения, %',
  overload_threshold_load_pct: 'Порог перегрузки, %',
  sample_count: 'Наблюдений на тесте',
  overload_true_positive: 'Верно найденных перегрузок',
  overload_false_positive: 'Ложных тревог',
  overload_false_negative: 'Пропущенных перегрузок',
  horizon_min: 'Горизонт, мин',
  model_version: 'Версия модели',
  selected_model: 'Выбранная модель',
};
const ratios = new Set([
  'risk_f1',
  'risk_precision',
  'risk_recall',
  'recall',
  'precision',
  'overload_recall',
  'overload_precision',
]);
export const metricLabel = (key: string) => labels[key] || key;
export function formatMetric(key: string, value: unknown): string {
  const numeric = numberValue(value);
  if (ratios.has(key))
    return numeric !== null && numeric >= 0 && numeric <= 1
      ? `${formatNumber(numeric * 100, 1)}%`
      : '—';
  if (numeric !== null) return formatNumber(numeric, 2);
  return typeof value === 'string' && value.trim() ? value : '—';
}
