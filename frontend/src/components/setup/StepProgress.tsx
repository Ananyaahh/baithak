import { SETUP_STEPS } from '../../state/eventDraft'

interface StepProgressProps {
  readonly step: number
  /** Highest step the user may jump to (earlier steps all valid). */
  readonly reachable: number
  readonly onSelect: (step: number) => void
}

/**
 * Three chapters on a hairline with a champagne bead that travels between
 * them. Completed and reachable chapters are buttons; the rest are inert.
 */
export function StepProgress({ step, reachable, onSelect }: StepProgressProps) {
  const pct = SETUP_STEPS.length > 1 ? (step / (SETUP_STEPS.length - 1)) * 100 : 0
  return (
    <nav className="chapters" aria-label="Event setup progress">
      <div className="chapters__track" aria-hidden="true">
        <div className="chapters__fill" style={{ transform: `scaleX(${pct / 100})` }} />
        <div className="chapters__bead" style={{ left: `${pct}%` }} />
      </div>
      <ol className="chapters__list">
        {SETUP_STEPS.map((s, i) => {
          const state = i === step ? 'current' : i < step ? 'complete' : 'upcoming'
          const canVisit = i !== step && i <= Math.max(reachable, step)
          return (
            <li key={s.id} className={`chapters__item chapters__item--${state}`}>
              <button
                type="button"
                className="chapters__button"
                aria-current={i === step ? 'step' : undefined}
                disabled={!canVisit}
                onClick={() => onSelect(i)}
              >
                <span className="chapters__numeral" aria-hidden="true">
                  {s.numeral}
                </span>
                <span className="chapters__label">
                  <span className="visually-hidden">
                    Step {i + 1} of {SETUP_STEPS.length}:{' '}
                  </span>
                  {s.label}
                  {state === 'complete' && <span className="visually-hidden"> (completed)</span>}
                </span>
              </button>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
