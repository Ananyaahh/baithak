import { useId, useState } from 'react'

import { RSVP_LABELS, nameKey, type Guest, type Household } from '../../state/guests/model'

interface GuestPickerProps {
  readonly label: string
  readonly description?: string
  readonly guests: readonly Guest[]
  readonly households: readonly Household[]
  /** Guests currently chosen. */
  readonly selected: readonly string[]
  readonly onToggle: (id: string) => void
  /** Why a guest cannot be chosen, or null. */
  readonly disabledReason?: (id: string) => string | null
  readonly emptyText?: string
  readonly maxVisible?: number
}

/**
 * Searchable list of guests to choose from. Each option is a toggle button,
 * so it works with Tab, Enter/Space and screen readers; unavailable guests
 * stay visible with the reason they cannot be chosen.
 */
export function GuestPicker({
  label,
  description,
  guests,
  households,
  selected,
  onToggle,
  disabledReason,
  emptyText = 'No other guests yet.',
  maxVisible = 60,
}: GuestPickerProps) {
  const id = useId()
  const [query, setQuery] = useState('')
  const key = nameKey(query)
  const householdName = (g: Guest) => households.find((h) => h.id === g.householdId)?.name ?? null
  const matches = guests.filter(
    (g) => !key || nameKey(g.fullName).includes(key) || nameKey(householdName(g) ?? '').includes(key),
  )
  const visible = matches.slice(0, maxVisible)

  return (
    <div className="picker" role="group" aria-labelledby={`${id}-label`}>
      <div className="picker__head">
        <span className="picker__label" id={`${id}-label`}>
          {label}
        </span>
        {selected.length > 0 && <span className="picker__count">{selected.length} chosen</span>}
      </div>
      {description && <p className="picker__description">{description}</p>}
      {guests.length > 6 && (
        <input
          className="picker__search"
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by name or household"
          aria-label={`Search guests for “${label}”`}
        />
      )}
      {guests.length === 0 ? (
        <p className="picker__empty">{emptyText}</p>
      ) : visible.length === 0 ? (
        <p className="picker__empty">No guests match “{query}”.</p>
      ) : (
        <ul className="picker__list">
          {visible.map((g) => {
            const reason = disabledReason?.(g.id) ?? null
            const chosen = selected.includes(g.id)
            const reasonId = `${id}-${g.id}-why`
            return (
              <li key={g.id}>
                <button
                  type="button"
                  className="picker__option"
                  aria-pressed={chosen}
                  aria-disabled={reason && !chosen ? true : undefined}
                  aria-describedby={reason && !chosen ? reasonId : undefined}
                  onClick={() => {
                    if (reason && !chosen) return
                    onToggle(g.id)
                  }}
                >
                  <span className="picker__mark" aria-hidden="true" />
                  <span className="picker__name">{g.fullName}</span>
                  <span className="picker__meta">
                    {householdName(g) ?? RSVP_LABELS[g.rsvp]}
                  </span>
                  {reason && !chosen && (
                    <span className="picker__why" id={reasonId}>
                      {reason}
                    </span>
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {matches.length > visible.length && (
        <p className="picker__more">Showing {visible.length} of {matches.length}. Search to narrow the list.</p>
      )}
    </div>
  )
}
