import { RSVP_LABELS, type GuestId, type GuestUniverseData } from '../../state/guests/model'
import { relationsOf } from '../../state/guests/reducer'

/** Compact identity preview shown on hover in the universe. */
export function GuestPreview({ data, id }: { readonly data: GuestUniverseData; readonly id: GuestId }) {
  const guest = data.guests.find((g) => g.id === id)
  if (!guest) return null
  const rel = relationsOf(data, id)
  const needs = [guest.requiresAccessibleSeating ? 'Accessible seating' : null, ...guest.dietary].filter(Boolean)
  const links = rel.prefers.length + rel.wishedBy.length
  return (
    <div className="gpreview">
      <p className="gpreview__eyebrow">{rel.household?.name ?? 'Independent guest'}</p>
      <p className="gpreview__name">{guest.fullName}</p>
      <p className="gpreview__meta">
        <span className="gpreview__rsvp" data-rsvp={guest.rsvp}>
          {RSVP_LABELS[guest.rsvp]}
        </span>
        {links > 0 && <span>{links} {links === 1 ? 'companion' : 'companions'}</span>}
        {rel.apart.length > 0 && <span className="gpreview__apart">{rel.apart.length} kept apart</span>}
      </p>
      {needs.length > 0 && <p className="gpreview__needs">{needs.join(' · ')}</p>}
    </div>
  )
}
