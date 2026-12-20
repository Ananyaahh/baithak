import type { UniverseCounts } from '../../state/guests/reducer'

interface LedgerProps {
  readonly counts: UniverseCounts
  /** Expected guest count from the event draft, if given. */
  readonly expected: number | null
}

/** The overview: a single typeset line of figures rather than dashboard cards. */
export function Ledger({ counts, expected }: LedgerProps) {
  const items: { label: string; value: number; tone?: string; detail?: string }[] = [
    { label: 'Guests', value: counts.guests, detail: expected ? `of ${expected} expected` : undefined },
    { label: 'Confirmed', value: counts.confirmed, tone: 'confirmed' },
    { label: 'Invited', value: counts.invited, tone: 'invited' },
    { label: 'Declined', value: counts.declined, tone: 'declined' },
    { label: 'Households', value: counts.households, detail: counts.seatTogether ? `${counts.seatTogether} together` : undefined },
    { label: 'Preferences', value: counts.preferences, tone: 'prefer', detail: counts.mutualPairs ? `${counts.mutualPairs} mutual` : undefined },
    { label: 'Keep apart', value: counts.keepApart, tone: 'apart' },
  ]
  return (
    <dl className="ledger" aria-label="Guest overview">
      {items.map((item) => (
        <div key={item.label} className="ledger__item" data-tone={item.tone}>
          <dt className="ledger__label">{item.label}</dt>
          <dd className="ledger__value">
            {item.value}
            {item.detail && <span className="ledger__detail">{item.detail}</span>}
          </dd>
        </div>
      ))}
    </dl>
  )
}
