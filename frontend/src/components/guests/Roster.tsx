import { memo } from 'react'

import { RSVP_LABELS, type Guest, type GuestId, type GuestUniverseData } from '../../state/guests/model'

interface RosterProps {
  readonly data: GuestUniverseData
  readonly matches: ReadonlySet<GuestId> | null
  readonly selectedId: GuestId | null
  /** In connect mode, why each guest cannot be chosen (null = can). */
  readonly connectReason: ((id: GuestId) => string | null) | null
  readonly targetId: GuestId | null
  readonly onChoose: (id: GuestId) => void
  readonly onHover: (id: GuestId | null) => void
}

/**
 * Every guest as a list grouped by household: the keyboard and screen-reader
 * route into the universe. Choosing a guest here selects them in the
 * universe; in connect mode it chooses the other guest.
 */
export const Roster = memo(function Roster({
  data,
  matches,
  selectedId,
  connectReason,
  targetId,
  onChoose,
  onHover,
}: RosterProps) {
  const visible = data.guests.filter((g) => !matches || matches.has(g.id))
  const groups: { id: string; name: string; together: boolean; guests: Guest[] }[] = []
  for (const h of data.households) {
    const guests = visible.filter((g) => g.householdId === h.id)
    if (guests.length) groups.push({ id: h.id, name: h.name, together: h.seatTogether, guests })
  }
  const singles = visible.filter((g) => !g.householdId)
  if (singles.length) groups.push({ id: 'independent', name: 'Independent guests', together: false, guests: singles })

  if (visible.length === 0)
    return <p className="roster__empty">{data.guests.length ? 'No guests match these filters.' : 'No guests yet.'}</p>

  return (
    <div className="roster">
      {groups.map((group) => (
        <section key={group.id} className="roster__group" aria-label={group.name}>
          <h3 className="roster__group-title">
            {group.name}
            {group.together && <span className="roster__together"> · together</span>}
          </h3>
          <ul className="roster__list">
            {group.guests.map((g) => {
              const reason = connectReason?.(g.id) ?? null
              const isSelf = g.id === selectedId
              return (
                <li key={g.id}>
                  <button
                    type="button"
                    className="roster__guest"
                    data-rsvp={g.rsvp}
                    aria-pressed={connectReason ? g.id === targetId : isSelf}
                    aria-disabled={connectReason && (isSelf || reason) ? true : undefined}
                    onClick={() => {
                      if (connectReason && (isSelf || reason)) return
                      onChoose(g.id)
                    }}
                    onMouseEnter={() => onHover(g.id)}
                    onMouseLeave={() => onHover(null)}
                    onFocus={() => onHover(g.id)}
                    onBlur={() => onHover(null)}
                  >
                    <span className="roster__dot" aria-hidden="true" />
                    <span className="roster__name">{g.fullName}</span>
                    <span className="roster__status">
                      {RSVP_LABELS[g.rsvp]}
                      {g.requiresAccessibleSeating ? ' · Accessible' : ''}
                      {g.origin === 'demo' ? ' · Demo' : ''}
                    </span>
                    {connectReason && !isSelf && reason && <span className="visually-hidden">. Unavailable: {reason}</span>}
                  </button>
                </li>
              )
            })}
          </ul>
        </section>
      ))}
    </div>
  )
})
