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
  const [prompt, setPrompt] = useState(''),
    [scenario, setScenario] = useState(
      scenarios.some((s) => s.id === 'peak') ? 'peak' : scenarios[0]?.id || '',
    ),
    [horizon, setHorizon] = useState(15);
  const [repository, setRepository] = useState(''),
    [branch, setBranch] = useState(''),
    [submitting, setSubmitting] = useState(false),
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
          'button:not([disabled]),input,textarea,select,summary,[href]',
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
        horizon_min: horizon,
        ...(repository.trim() ? { repository_url: repository.trim() } : {}),
        ...(branch.trim() ? { branch: branch.trim() } : {}),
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
          Выберите сценарий и опишите, что команде нужно проверить в сети.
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
                value={horizon}
                onChange={(event) => setHorizon(Number(event.target.value))}
                disabled={submitting}
              >
                {[15, 30, 60].map((h) => (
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
          <details className="repository-settings">
            <summary>Дополнительно: репозиторий и ветка</summary>
            <label className="field-label" htmlFor="task-repository">
              URL репозитория
            </label>
            <input
              id="task-repository"
              type="url"
              pattern="https?://.*"
              placeholder="https://…"
              value={repository}
              onChange={(event) => setRepository(event.target.value)}
              disabled={submitting}
            />
            <label className="field-label" htmlFor="task-branch">
              Ветка
            </label>
            <input
              id="task-branch"
              maxLength={255}
              placeholder="Необязательно"
              value={branch}
              onChange={(event) => setBranch(event.target.value)}
              disabled={submitting}
            />
          </details>
          <p className="form-source-note">
            {mode === 'demo'
              ? 'Demo: синтетические данные, без запуска агентов.'
              : 'Синтетический сценарий. Состояние и результат получаем от backend.'}
          </p>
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
