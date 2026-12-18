import { useEffect, useRef, useState } from 'react';
import { ArrowRight, LoaderCircle, Radio, X } from 'lucide-react';
import type { Mode, Scenario, TaskInput } from '../domain';
export function TaskForm({
  scenarios,
  mode,
  onClose,
  onCreate,
}: {
  scenarios: Scenario[];
  mode: Mode;
  onClose: () => void;
  onCreate: (input: TaskInput) => Promise<void>;
}) {
  const [useLLM, setUseLLM] = useState(false);
  const [prompt, setPrompt] = useState(''),
    [scenario, setScenario] = useState(
      scenarios.some((s) => s.id === 'peak') ? 'peak' : scenarios[0]?.id || '',
    ),
    [horizon, setHorizon] = useState(15);
  const horizons = scenario === 'city' ? [60] : scenario === 'netdata' ? [30, 60] : [15, 30, 60];
  const selectedHorizon = horizons.includes(horizon) ? horizon : horizons[0];
  const [submitting, setSubmitting] = useState(false),
    [error, setError] = useState('');
  const root = useRef<HTMLDivElement>(null),
    first = useRef<HTMLTextAreaElement>(null),
    busy = useRef(false);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null,
      overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    first.current?.focus();
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy.current) onClose();
      if (event.key !== 'Tab') return;
      const elements = Array.from(
        root.current?.querySelectorAll<HTMLElement>(
          'button:not([disabled]),input,textarea,select,[href]',
        ) || [],
      ).filter((element) => element.getClientRects().length > 0);
      if (!elements.length) return;
      const firstElement = elements[0],
        lastElement = elements[elements.length - 1];
      if (event.shiftKey && document.activeElement === firstElement) {
        event.preventDefault();
        lastElement.focus();
      }
      if (!event.shiftKey && document.activeElement === lastElement) {
        event.preventDefault();
        firstElement.focus();
      }
    };
    document.addEventListener('keydown', keyboard);
    return () => {
      document.body.style.overflow = overflow;
      document.removeEventListener('keydown', keyboard);
      previous?.focus();
    };
  }, [onClose]);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!prompt.trim()) {
      setError('Опишите задачу для команды.');
      return;
    }
    busy.current = true;
    setSubmitting(true);
    setError('');
    try {
      await onCreate({
        prompt: prompt.trim(),
        scenario_id: scenario,
        ...(mode === 'live' && useLLM ? { use_llm: true } : {}),
        horizon_min: selectedHorizon,
      });
    } catch (error) {
      setError(error instanceof Error ? error.message : 'Не удалось создать задачу');
    } finally {
      busy.current = false;
      setSubmitting(false);
    }
  }
  return (
    <div className="modal-backdrop">
      <div
        className="task-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="task-form-title"
        ref={root}
      >
        <div className="modal-heading">
          <span className="modal-icon">
            <Radio size={23} />
          </span>
          <button
            className="icon-button"
            aria-label="Закрыть форму"
            onClick={onClose}
            disabled={submitting}
          >
            <X size={20} />
          </button>
        </div>
        <div className="eyebrow">НОВАЯ ЗАДАЧА · {mode === 'demo' ? 'DEMO' : 'BACKEND'}</div>
        <h2 id="task-form-title">Какую проблему решаем?</h2>
        <p className="modal-intro">
          Выберите датасет и сценарий, затем опишите, что команде нужно проверить в сети.
        </p>
        <form onSubmit={(event) => void submit(event)}>
          <label className="field-label" htmlFor="task-prompt">
            Задача для команды
          </label>
          <textarea
            ref={first}
            id="task-prompt"
            placeholder="Например: спрогнозируй перегрузку станций в час пик и предложи безопасное перераспределение спроса…"
            rows={4}
            maxLength={10000}
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            required
            disabled={submitting}
          />
          <button
            className="text-button prompt-example"
            type="button"
            disabled={submitting}
            onClick={() =>
              setPrompt(
                'Спрогнозируй нагрузку станций в час пик, найди риски перегрузки и сравни допустимое перераспределение спроса с baseline.',
              )
            }
          >
            Использовать пример задачи
          </button>
          <div className="form-two-columns">
            <div>
              <label className="field-label" htmlFor="task-scenario">
                Сценарий сети
              </label>
              <select
                id="task-scenario"
                value={scenario}
                onChange={(event) => setScenario(event.target.value)}
                disabled={submitting}
                required
              >
                {scenarios.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="field-label" htmlFor="task-horizon">
                Горизонт прогноза
              </label>
              <select
                id="task-horizon"
                value={selectedHorizon}
                onChange={(event) => setHorizon(Number(event.target.value))}
                disabled={submitting}
              >
                {horizons.map((h) => (
                  <option key={h} value={h}>
                    {h} минут
                  </option>
                ))}
              </select>
            </div>
          </div>
          <p className="scenario-description">
            {scenarios.find((s) => s.id === scenario)?.description}
          </p>
          <p className="form-source-note">
            {mode === 'demo'
              ? 'Demo: синтетические данные, без запуска агентов.'
              : scenario === 'lte_stress'
                ? 'Полусинтетическая симуляция · История LTE реальная. Ёмкость 100 Мбит/с, кольцо связей и удвоение спроса заданы для эксперимента.'
              : scenarios.find((s) => s.id === scenario)?.synthetic_data === false
                ? 'Real Data · Реальные исторические измерения. Прогноз рассчитывается на сервере; оптимизация без топологии недоступна.'
                : scenarios.find((s) => s.id === scenario)?.synthetic_data === true
                  ? 'Synthetic · Синтетические CSV. Прогноз и симуляция рассчитываются на сервере.'
                  : 'Источник и результат получаем от backend.'}
          </p>
          {mode === 'live' && (
            <label className="llm-option">
              <input
                type="checkbox"
                checked={useLLM}
                disabled={submitting}
                onChange={(e) => setUseLLM(e.target.checked)}
              />
              <span>
                <strong>Подключить ИИ-агентов</strong>
                Провайдер сервера (GigaChat или OpenRouter) получит до 500 символов задачи и сводку расчёта. Возможен расход токенов.
              </span>
            </label>
          )}
          {error && (
            <div className="notice error-notice" role="alert">
              {error}
            </div>
          )}
          <div className="modal-footer">
            <button
              className="button secondary"
              type="button"
              onClick={onClose}
              disabled={submitting}
            >
              Отмена
            </button>
            <button className="button primary" type="submit" disabled={submitting || !scenario}>
              {submitting ? <LoaderCircle className="spin" size={17} /> : <ArrowRight size={17} />}
              Запустить задачу
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
