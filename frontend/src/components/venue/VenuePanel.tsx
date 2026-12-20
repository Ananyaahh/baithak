import { useId, useState } from 'react'

import {
  VENUE_LIMITS,
  ZONE_TONES,
  demoVenue,
  newTableId,
  totalSeats,
  type TableId,
  type VenueLayout,
} from '../../state/venue/model'
import type { VenueAction } from '../../state/venue/reducer'

interface VenuePanelProps {
  readonly layout: VenueLayout
  readonly dispatch: (a: VenueAction) => void
  readonly selectedTableId: TableId | null
  readonly onSelect: (id: TableId | null) => void
  readonly overlaps: ReadonlySet<TableId>
  /** Expected guest count from the event draft, if given. */
  readonly expected: number | null
  /** Guests currently on the list who are not declined. */
  readonly attending: number
  readonly onAnnounce: (text: string) => void
}

const TURN = Math.PI / 12

/** Page 4 controls: the room's capacity, tables, zones and the selected table. */
export function VenuePanel({ layout, dispatch, selectedTableId, onSelect, overlaps, expected, attending, onAnnounce }: VenuePanelProps) {
  const uid = useId()
  const [zoneName, setZoneName] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [confirmClear, setConfirmClear] = useState(false)
  const seats = totalSeats(layout)
  const target = Math.max(expected ?? 0, attending)
  const diff = seats - target
  const selected = layout.tables.find((t) => t.id === selectedTableId) ?? null
  const hasDemo = layout.tables.some((t) => t.origin === 'demo')

  return (
    <div className="vpanel">
      <header className="wpanel__head">
        <p className="wpanel__eyebrow">Stage III</p>
        <h1 className="wpanel__title" tabIndex={-1} id="workspace-title">
          Design your venue
        </h1>
        <p className="wpanel__lede">Arrange the tables in the room. Drag one to move it; choose one to shape it.</p>
      </header>

      <dl className="capacity" aria-label="Capacity">
        <div>
          <dt>Tables</dt>
          <dd>{layout.tables.length}</dd>
        </div>
        <div>
          <dt>Seats</dt>
          <dd>{seats}</dd>
        </div>
        <div>
          <dt>{expected ? 'Expected' : 'Guests'}</dt>
          <dd>{target}</dd>
        </div>
      </dl>
      <p className="capacity__verdict" data-tone={target === 0 ? 'neutral' : diff >= 0 ? 'ok' : 'short'} role="status">
        {target === 0
          ? 'Add guests or an expected count to compare with your seats.'
          : diff >= 0
            ? `Room for everyone, with ${diff} ${diff === 1 ? 'seat' : 'seats'} to spare.`
            : `${-diff} ${diff === -1 ? 'seat' : 'seats'} short of ${expected && expected >= attending ? 'the expected count' : 'your guest list'}.`}
      </p>

      {hasDemo && (
        <p className="wpanel__demo">
          <span className="gu__demo-tag">Starting layout</span> An illustrative room to begin with — change anything.
        </p>
      )}

      <div className="vpanel__add">
        <button
          type="button"
          className="ghostbutton"
          disabled={layout.tables.length >= VENUE_LIMITS.tables}
          onClick={() => {
            const id = newTableId()
            dispatch({ type: 'add-table', shape: 'round', id })
            onSelect(id)
            onAnnounce('Round table added.')
          }}
        >
          + Round table
        </button>
        <button
          type="button"
          className="ghostbutton"
          disabled={layout.tables.length >= VENUE_LIMITS.tables}
          onClick={() => {
            const id = newTableId()
            dispatch({ type: 'add-table', shape: 'rect', id })
            onSelect(id)
            onAnnounce('Banquet table added.')
          }}
        >
          + Banquet table
        </button>
      </div>

      {selected ? (
        <section className="inspector" aria-labelledby={`${uid}-ins`}>
          <div className="inspector__head">
            <h2 id={`${uid}-ins`} className="wpanel__section">
              Selected table
            </h2>
            <button type="button" className="textbutton" onClick={() => onSelect(null)}>
              Done
            </button>
          </div>
          {overlaps.has(selected.id) && (
            <p className="inspector__warn" role="alert">
              This table is too close to another — chairs would collide. Drag it apart.
            </p>
          )}
          <label className="inspector__field">
            <span>Name</span>
            <input
              className="connect__input"
              value={selected.name}
              maxLength={VENUE_LIMITS.tableName}
              onChange={(e) => dispatch({ type: 'update-table', id: selected.id, patch: { name: e.target.value } })}
            />
          </label>
          <div className="inspector__row">
            <span className="inspector__label">Shape</span>
            <div className="segmented" role="group" aria-label="Table shape">
              {(['round', 'rect'] as const).map((s) => (
                <button
                  key={s}
                  type="button"
                  aria-pressed={selected.shape === s}
                  onClick={() => dispatch({ type: 'update-table', id: selected.id, patch: { shape: s } })}
                >
                  {s === 'round' ? 'Round' : 'Banquet'}
                </button>
              ))}
            </div>
          </div>
          <div className="inspector__row">
            <span className="inspector__label" id={`${uid}-seats`}>
              Seats
            </span>
            <div className="stepper" role="group" aria-labelledby={`${uid}-seats`}>
              <button
                type="button"
                aria-label="Fewer seats"
                disabled={selected.seats <= VENUE_LIMITS[selected.shape].min}
                onClick={() => dispatch({ type: 'update-table', id: selected.id, patch: { seats: selected.seats - 1 } })}
              >
                −
              </button>
              <output aria-live="polite">{selected.seats}</output>
              <button
                type="button"
                aria-label="More seats"
                disabled={selected.seats >= VENUE_LIMITS[selected.shape].max}
                onClick={() => dispatch({ type: 'update-table', id: selected.id, patch: { seats: selected.seats + 1 } })}
              >
                +
              </button>
            </div>
          </div>
          <label className="inspector__row">
            <span className="inspector__label">Zone</span>
            <select
              className="inspector__select"
              value={selected.zoneId ?? ''}
              onChange={(e) => dispatch({ type: 'update-table', id: selected.id, patch: { zoneId: e.target.value || null } })}
            >
              <option value="">No zone</option>
              {layout.zones.map((z) => (
                <option key={z.id} value={z.id}>
                  {z.name}
                </option>
              ))}
            </select>
          </label>
          <label className="switch">
            <input
              type="checkbox"
              checked={selected.accessible}
              onChange={(e) => dispatch({ type: 'update-table', id: selected.id, patch: { accessible: e.target.checked } })}
            />
            <span className="switch__track" aria-hidden="true" />
            <span className="switch__text">Accessible table (step-free, room for a wheelchair)</span>
          </label>
          <div className="inspector__row">
            <span className="inspector__label">Rotate</span>
            <div className="segmented" role="group" aria-label="Rotate table">
              <button type="button" onClick={() => dispatch({ type: 'rotate-table', id: selected.id, by: TURN })}>
                ↺ 15°
              </button>
              <button type="button" onClick={() => dispatch({ type: 'rotate-table', id: selected.id, by: -TURN })}>
                ↻ 15°
              </button>
            </div>
          </div>
          <div className="inspector__actions">
            <button
              type="button"
              className="textbutton"
              disabled={layout.tables.length >= VENUE_LIMITS.tables}
              onClick={() => {
                dispatch({ type: 'duplicate-table', id: selected.id })
                onAnnounce(`${selected.name} duplicated.`)
              }}
            >
              Duplicate
            </button>
            {confirmDelete ? (
              <span className="inspector__confirm" role="alert">
                Remove {selected.name}?
                <button type="button" className="textbutton" onClick={() => setConfirmDelete(false)}>
                  Keep
                </button>
                <button
                  type="button"
                  className="dangerbutton"
                  onClick={() => {
                    dispatch({ type: 'remove-table', id: selected.id })
                    onSelect(null)
                    setConfirmDelete(false)
                    onAnnounce(`${selected.name} removed.`)
                  }}
                >
                  Remove
                </button>
              </span>
            ) : (
              <button type="button" className="textbutton textbutton--danger" onClick={() => setConfirmDelete(true)}>
                Remove table
              </button>
            )}
          </div>
          <p className="inspector__hint">Tip: drag the table in the room. It stays inside the brass border.</p>
        </section>
      ) : (
        <section aria-labelledby={`${uid}-tables`}>
          <h2 id={`${uid}-tables`} className="wpanel__section">
            Tables
          </h2>
          {layout.tables.length === 0 ? (
            <p className="profile__none">An empty room. Add a round or banquet table to begin.</p>
          ) : (
            <ul className="tlist">
              {layout.tables.map((t) => {
                const zone = layout.zones.find((z) => z.id === t.zoneId)
                return (
                  <li key={t.id}>
                    <button type="button" className="tlist__item" onClick={() => onSelect(t.id)} data-warn={overlaps.has(t.id) || undefined}>
                      <span className="tlist__shape" data-shape={t.shape} aria-hidden="true" />
                      <span className="tlist__name">{t.name || 'Untitled'}</span>
                      <span className="tlist__meta">
                        {t.seats} seats{zone ? ` · ${zone.name}` : ''}
                        {t.accessible ? ' · accessible' : ''}
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </section>
      )}

      <section aria-labelledby={`${uid}-zones`}>
        <h2 id={`${uid}-zones`} className="wpanel__section">
          Zones
        </h2>
        <p className="wpanel__small">Areas of the room guests can prefer, such as “Near the stage”. Choose a table to place it in a zone.</p>
        <ul className="zlist">
          {layout.zones.map((z) => (
            <li key={z.id}>
              <span className="zlist__dot" style={{ background: ZONE_TONES[z.tone % ZONE_TONES.length] }} aria-hidden="true" />
              <input
                className="zlist__name"
                aria-label="Zone name"
                defaultValue={z.name}
                maxLength={VENUE_LIMITS.zoneName}
                onBlur={(e) => dispatch({ type: 'rename-zone', id: z.id, name: e.target.value })}
              />
              <span className="zlist__count">{layout.tables.filter((t) => t.zoneId === z.id).length} tables</span>
              <button
                type="button"
                className="textbutton"
                aria-label={`Remove zone ${z.name}`}
                onClick={() => {
                  dispatch({ type: 'remove-zone', id: z.id })
                  onAnnounce(`Zone ${z.name} removed; its tables now have no zone.`)
                }}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
        <form
          className="zlist__add"
          onSubmit={(e) => {
            e.preventDefault()
            const name = zoneName.trim()
            if (!name) return
            if (layout.zones.some((z) => z.name.toLowerCase() === name.toLowerCase())) {
              onAnnounce(`A zone called ${name} already exists.`)
              return
            }
            dispatch({ type: 'add-zone', name })
            setZoneName('')
            onAnnounce(`Zone ${name} added.`)
          }}
        >
          <label className="visually-hidden" htmlFor={`${uid}-zone`}>
            New zone name
          </label>
          <input
            id={`${uid}-zone`}
            className="connect__input"
            placeholder="New zone, e.g. Dance floor side"
            value={zoneName}
            maxLength={VENUE_LIMITS.zoneName}
            onChange={(e) => setZoneName(e.target.value)}
          />
          <button type="submit" className="textbutton" disabled={!zoneName.trim() || layout.zones.length >= VENUE_LIMITS.zones}>
            Add
          </button>
        </form>
      </section>

      <div className="vpanel__reset">
        {confirmClear ? (
          <span className="inspector__confirm" role="alert">
            Clear every table and zone?
            <button type="button" className="textbutton" onClick={() => setConfirmClear(false)}>
              Keep
            </button>
            <button
              type="button"
              className="dangerbutton"
              onClick={() => {
                dispatch({ type: 'load', layout: { ...layout, tables: [], zones: [] } })
                onSelect(null)
                setConfirmClear(false)
                onAnnounce('The room is empty.')
              }}
            >
              Clear
            </button>
          </span>
        ) : (
          <>
            <button type="button" className="textbutton" onClick={() => setConfirmClear(true)} disabled={layout.tables.length === 0}>
              Start from an empty room
            </button>
            <button
              type="button"
              className="textbutton"
              onClick={() => {
                dispatch({ type: 'load', layout: demoVenue() })
                onSelect(null)
                onAnnounce('Starting layout restored.')
              }}
            >
              Restore starting layout
            </button>
          </>
        )}
      </div>
    </div>
  )
}
