import { AnimatePresence, motion } from 'motion/react'

import {
  GUEST_BY_ID,
  GUESTS_BY_TABLE,
  TABLE_BY_ID,
  otherGuest,
  relationshipsOf,
  type SampleGuest,
  type TableId,
} from '../../data/sampleVenue'
import { useVenue, venueStore } from '../../state/venueStore'

function GuestRelations({ guest }: { readonly guest: SampleGuest }) {
  const rels = relationshipsOf(guest.id)
  const companions = rels.filter((r) => r.kind === 'companion')
  const apart = rels.filter((r) => r.kind === 'keep-apart')

  const describe = (id: string) => {
    const g = GUEST_BY_ID.get(id)
    if (!g) return null
    const table = TABLE_BY_ID.get(g.tableId)
    return (
      <li key={id}>
        <button type="button" className="relation__guest" onClick={() => venueStore.selectGuest(id)}>
          {g.name}
        </button>
        <span className="relation__where">
          {g.tableId === guest.tableId ? 'same table' : table?.name}
        </span>
      </li>
    )
  }

  return (
    <div className="guest-detail">
      <p className="panel__eyebrow">Selected guest</p>
      <h3 className="guest-detail__name">{guest.name}</h3>
      <dl className="relations">
        <div className="relations__group">
          <dt>
            <span className="swatch swatch--companion" aria-hidden="true" />
            Wants to sit with
          </dt>
          <dd>
            {companions.length ? (
              <ul>{companions.map((r) => describe(otherGuest(r, guest.id)))}</ul>
            ) : (
              <span className="relations__none">No companion preferences</span>
            )}
          </dd>
        </div>
        {apart.length > 0 && (
          <div className="relations__group">
            <dt>
              <span className="swatch swatch--conflict" aria-hidden="true" />
              Keep apart from
            </dt>
            <dd>
              <ul>{apart.map((r) => describe(otherGuest(r, guest.id)))}</ul>
            </dd>
          </div>
        )}
      </dl>
    </div>
  )
}

function PanelBody({ tableId }: { readonly tableId: TableId }) {
  const table = TABLE_BY_ID.get(tableId)
  const guests = GUESTS_BY_TABLE.get(tableId) ?? []
  const selectedGuestId = useVenue((s) => s.selectedGuestId)
  const selectedGuest = selectedGuestId ? GUEST_BY_ID.get(selectedGuestId) : undefined
  if (!table) return null

  return (
    <>
      <header className="panel__header">
        <div>
          <p className="panel__eyebrow">Sample table</p>
          <h2 className="panel__title" id="table-panel-title">
            {table.name}
          </h2>
        </div>
        <button
          type="button"
          className="panel__close"
          onClick={() => venueStore.clear()}
          aria-label="Close table details"
        >
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M4 4l8 8M12 4l-8 8" />
          </svg>
        </button>
      </header>

      <p className="panel__meta">
        {guests.length} of {table.seats} seats filled
      </p>

      <ul className="guest-list" aria-label={`Guests at ${table.name}`}>
        {guests.map((g) => (
          <li key={g.id}>
            <button
              type="button"
              className="guest-list__button"
              aria-pressed={selectedGuestId === g.id}
              onClick={() => venueStore.toggleGuest(g.id)}
              onMouseEnter={() => venueStore.hoverGuest(g.id)}
              onMouseLeave={() => venueStore.hoverGuest(null)}
              onFocus={() => venueStore.hoverGuest(g.id)}
              onBlur={() => venueStore.hoverGuest(null)}
            >
              <span className="guest-list__dot" aria-hidden="true" />
              {g.name}
            </button>
          </li>
        ))}
      </ul>

      {selectedGuest && <GuestRelations guest={selectedGuest} />}

      <p className="panel__note">Illustrative sample — not an optimized seating plan.</p>
    </>
  )
}

/** Contextual details for the selected table (and guest, if any). */
export function TablePanel() {
  const tableId = useVenue((s) => s.selectedTableId)
  const table = tableId ? TABLE_BY_ID.get(tableId) : undefined
  const guestId = useVenue((s) => s.selectedGuestId)
  const guest = guestId ? GUEST_BY_ID.get(guestId) : undefined

  const prefCount = guest ? relationshipsOf(guest.id).length : 0
  const announcement = guest
    ? `${guest.name} selected, ${prefCount} seating ${prefCount === 1 ? 'preference' : 'preferences'}.`
    : table
      ? `${table.name} selected, ${GUESTS_BY_TABLE.get(table.id)?.length ?? 0} of ${table.seats} seats filled.`
      : ''

  return (
    <>
      <p className="visually-hidden" aria-live="polite">
        {announcement}
      </p>
      <AnimatePresence>
        {tableId && (
          <motion.aside
            key="panel"
            className="panel"
            aria-labelledby="table-panel-title"
            initial={{ opacity: 0, x: 24 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: 24 }}
            transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
          >
            <PanelBody tableId={tableId} />
          </motion.aside>
        )}
      </AnimatePresence>
    </>
  )
}
