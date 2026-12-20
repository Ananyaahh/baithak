import './journey.css'

export type Stage = 'introduction' | 'event-setup' | 'guests' | 'venue' | 'optimize' | 'review'

const JOURNEY: readonly { readonly stage: Stage; readonly numeral: string; readonly label: string }[] = [
  { stage: 'event-setup', numeral: 'I', label: 'Event' },
  { stage: 'guests', numeral: 'II', label: 'Guests' },
  { stage: 'venue', numeral: 'III', label: 'Venue' },
  { stage: 'optimize', numeral: 'IV', label: 'Seating' },
  { stage: 'review', numeral: 'V', label: 'Review' },
]

export interface StageStatus {
  /** A short note shown under the label, e.g. "22 guests". */
  readonly note?: string
  readonly done?: boolean
}

interface JourneyNavProps {
  readonly current: Stage
  readonly status: Partial<Record<Stage, StageStatus>>
  readonly onNavigate: (stage: Stage) => void
  /** Stages that cannot be entered yet, with the reason shown on hover/focus. */
  readonly locked?: Partial<Record<Stage, string>>
  readonly className?: string
}

/**
 * The journey through Baithak as a fine engraved line of stations — not a
 * sidebar. Every stage stays reachable so organizers can go back without
 * losing anything; drafts live above the pages.
 */
export function JourneyNav({ current, status, onNavigate, locked = {}, className }: JourneyNavProps) {
  const index = JOURNEY.findIndex((j) => j.stage === current)
  return (
    <nav className={['journey', className].filter(Boolean).join(' ')} aria-label="Planning journey">
      <ol className="journey__list">
        {JOURNEY.map((j, i) => {
          const reason = locked[j.stage]
          const st = status[j.stage]
          return (
            <li key={j.stage} className="journey__item" data-state={i < index ? 'past' : i === index ? 'current' : 'future'} data-done={st?.done || undefined}>
              <button
                type="button"
                className="journey__station"
                aria-current={i === index ? 'step' : undefined}
                aria-disabled={reason ? true : undefined}
                title={reason}
                onClick={() => {
                  if (!reason && j.stage !== current) onNavigate(j.stage)
                }}
              >
                <span className="journey__numeral" aria-hidden="true">
                  {j.numeral}
                </span>
                <span className="journey__label">{j.label}</span>
                {st?.note && <span className="journey__note">{st.note}</span>}
                {reason && <span className="visually-hidden"> — {reason}</span>}
              </button>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
