import { useState } from 'react';
import { Check, Copy, Code2, FileCode2 } from 'lucide-react';
export function CodeDiff({ diff }: { diff: string | null | undefined }) {
  const [copied, setCopied] = useState(false),
    [copyError, setCopyError] = useState(false);
  const lines = diff ? diff.split('\n') : [],
    added = lines.filter((l) => l.startsWith('+') && !l.startsWith('+++')).length,
    removed = lines.filter((l) => l.startsWith('-') && !l.startsWith('---')).length;
  async function copy() {
    try {
      await navigator.clipboard.writeText(diff || '');
      setCopied(true);
      setCopyError(false);
    } catch {
      setCopyError(true);
    }
  }
  return (
    <section className="panel diff-panel">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">ИЗМЕНЕНИЯ КОДА</div>
          <h2>Code diff</h2>
        </div>
        <div className="diff-actions">
          {!!diff && (
            <span className="diff-stats">
              <span>+{added}</span>
              <span>−{removed}</span>
            </span>
          )}
          <button
            className="icon-button"
            type="button"
            title="Копировать diff"
            aria-label="Копировать diff"
            disabled={!diff}
            onClick={() => void copy()}
          >
            {copied ? <Check size={16} /> : <Copy size={16} />}
          </button>
        </div>
      </div>
      {diff ? (
        <>
          <div className="diff-file">
            <FileCode2 size={15} />
            <span>Unified diff</span>
            <span className="muted">Только просмотр</span>
          </div>
          <div className="code-scroll" tabIndex={0} role="region" aria-label="Содержимое патча">
            <pre>
              {lines.map((line, index) => (
                <div
                  key={index}
                  className={
                    line.startsWith('@@')
                      ? 'diff-hunk'
                      : line.startsWith('+') && !line.startsWith('+++')
                        ? 'diff-added'
                        : line.startsWith('-') && !line.startsWith('---')
                          ? 'diff-removed'
                          : 'diff-context'
                  }
                >
                  <span className="line-number" aria-hidden="true">
                    {index + 1}
                  </span>
                  <code>{line || ' '}</code>
                </div>
              ))}
            </pre>
          </div>
        </>
      ) : (
        <div className="empty-visual short">
          <Code2 size={26} />
          <h3>Изменения пока не получены</h3>
          <p>Здесь появится патч, который вернёт команда.</p>
        </div>
      )}
      {copyError && (
        <p className="panel-note" role="status">
          Копирование недоступно. Текст патча можно выделить вручную.
        </p>
      )}
    </section>
  );
}
