import { useId, useState } from 'react'

import { GuestPortrait } from '../../portraits/GuestPortrait'
import { backdropFor } from '../../portraits/traits'
import type { EventDraft } from '../../state/eventDraft'
import { RSVP_LABELS, nameKey, type GuestId, type GuestUniverseData } from '../../state/guests/model'
import { relationsOf } from '../../state/guests/reducer'
import { ApiError, currentRevisionFrom, publishPlan } from '../../state/seating/api'
import { downloadText } from '../../state/seating/exportSeed'
import { checkSeating, ruleText, seatOrder, type SeatingResult } from '../../state/seating/model'
import type { TableId, VenueLayout } from '../../state/venue/model'
import { ResultSummary } from './ResultSummary'

interface ReviewPanelProps {
  readonly draft: EventDraft
  readonly data: GuestUniverseData
  readonly layout: VenueLayout
  readonly seating: SeatingResult
  readonly onChange: (r: SeatingResult) => void
  readonly selectedTableId: TableId | null
  readonly onSelectTable: (id: TableId | null) => void
  readonly onHighlight: (ids: readonly GuestId[]) => void
  readonly revision: number | null
  readonly onRevision: (r: number) => void
  readonly onAnnounce: (text: string) => void
}

function csvCell(v: string) {
  return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v
}

/** Page 6: explore the arrangement, adjust it, and publish it when the server allows. */
export function ReviewPanel(props: ReviewPanelProps) {
  const { draft, data, layout, seating, onChange, selectedTableId, onSelectTable, onHighlight, revision, onRevision, onAnnounce } = props
  const uid = useId()
  const [query, setQuery] = useState('')
  const [busy, setBusy] = useState(false)
  const [pubError, setPubError] = useState<string | null>(null)
  const [needsAck, setNeedsAck] = useState(false)
  const check = checkSeating(data, layout, seating.assignments, seating.includeInvited)
  const order = seatOrder(data, seating.assignments)
  const table = layout.tables.find((t) => t.id === selectedTableId) ?? null
  const guestsAt = (t: TableId) => (order.get(t) ?? []).map((id) => data.guests.find((g) => g.id === id)).filter((g) => !!g)
  const unseated = data.guests.filter(
    (g) => (g.rsvp === 'confirmed' || (seating.includeInvited && g.rsvp === 'invited')) && !seating.assignments.has(g.id),
  )
  const server = seating.kind === 'server' ? seating.server : null
  const found =
    query.trim().length > 1 ? data.guests.filter((g) => nameKey(g.fullName).includes(nameKey(query))).slice(0, 6) : []

  const move = (guestId: GuestId, to: TableId | '') => {
    const next = new Map(seating.assignments)
    if (to) next.set(guestId, to)
    else next.delete(guestId)
    onChange({ ...seating, assignments: next, adjusted: true })
    const g = data.guests.find((x) => x.id === guestId)
    const t = layout.tables.find((x) => x.id === to)
    onAnnounce(t ? `${g?.fullName} moved to ${t.name}.` : `${g?.fullName} unseated.`)
  }

  const publish = async (ack: boolean) => {
    if (!server?.planId || revision === null) return
    setBusy(true)
    setPubError(null)
    try {
      const pub = await publishPlan(server.connection, revision, server.planId, ack)
      onRevision(pub.publication.event_revision)
      onChange({ ...seating, server: { ...server, publication: pub } })
      setNeedsAck(false)
      onAnnounce(`Published by the server: publication #${pub.publication.sequence_number}.`)
    } catch (e) {
      const current = currentRevisionFrom(e)
      if (e instanceof ApiError && e.details.reason === 'stale_plan') {
        setNeedsAck(true)
        setPubError('The server says this plan is stale: the event’s inputs changed after it was solved.')
      } else if (current !== null) {
        onRevision(current)
        setPubError(`The event moved to revision ${current}. Revision updated — publish again to confirm.`)
      } else setPubError(e instanceof ApiError ? e.message : 'Publishing failed.')
    } finally {
      setBusy(false)
    }
  }

  const exportCsv = () => {
    const rows = [['Table', 'Guest', 'RSVP', 'Household', 'Dietary', 'Accessible seating']]
    for (const t of layout.tables)
      for (const g of guestsAt(t.id))
        rows.push([
          t.name,
          g.fullName,
          RSVP_LABELS[g.rsvp],
          data.households.find((h) => h.id === g.householdId)?.name ?? '',
          g.dietary.join('; '),
          g.requiresAccessibleSeating ? 'yes' : '',
        ])
    for (const g of unseated) rows.push(['(unseated)', g.fullName, RSVP_LABELS[g.rsvp], '', g.dietary.join('; '), ''])
    const base = (draft.fields.name.trim() || 'baithak').replace(/[^\w-]+/g, '-').toLowerCase()
    downloadText(`${base}-seating.csv`, rows.map((r) => r.map(csvCell).join(',')).join('\n'), 'text/csv')
    onAnnounce('Seating downloaded as CSV.')
  }

  return (
    <div className="rpanel">
      <header className="wpanel__head">
        <p className="wpanel__eyebrow">Stage V</p>
        <h1 className="wpanel__title" tabIndex={-1} id="workspace-title">
          Review and publish
        </h1>
        <p className="wpanel__lede">Walk the room table by table. Move anyone by hand; Baithak re-checks every rule.</p>
      </header>

      <ResultSummary result={seating} check={check} />

      <section aria-labelledby={`${uid}-rules`}>
        <h2 id={`${uid}-rules`} className="wpanel__section">
          Hard rules <span className="profile__count">{check.violations.length === 0 ? 'all hold' : `${check.violations.length} ${check.violations.length === 1 ? 'issue' : 'issues'}`}</span>
        </h2>
        {check.violations.length === 0 ? (
          <p className="wpanel__small">Everyone included has exactly one seat, no table is over capacity, households marked together share a table, kept-apart guests never meet, and accessible needs are met.</p>
        ) : (
          <ul className="violations">
            {check.violations.map((v, i) => (
              <li key={i}>
                <button
                  type="button"
                  className="violations__item"
                  onClick={() => {
                    onHighlight(v.guestIds)
                    if (v.tableId) onSelectTable(v.tableId)
                  }}
                >
                  <span className="violations__rule">{v.rule}</span>
                  <span>
                    {v.message}
                    <small>{ruleText(v.rule)}</small>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby={`${uid}-find`}>
        <h2 id={`${uid}-find`} className="wpanel__section">
          Find a guest
        </h2>
        <input
          className="gu__search"
          type="search"
          placeholder="Name"
          aria-labelledby={`${uid}-find`}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        {found.length > 0 && (
          <ul className="found">
            {found.map((g) => {
              const t = layout.tables.find((x) => x.id === seating.assignments.get(g.id))
              return (
                <li key={g.id}>
                  <button
                    type="button"
                    onClick={() => {
                      onHighlight([g.id])
                      onSelectTable(t?.id ?? null)
                    }}
                  >
                    {g.fullName} <span>{t ? t.name : g.rsvp === 'declined' ? 'declined' : 'not seated'}</span>
                  </button>
                </li>
              )
            })}
          </ul>
        )}
      </section>

      {table ? (
        <section aria-labelledby={`${uid}-table`} className="tdetail">
          <div className="inspector__head">
            <h2 id={`${uid}-table`} className="wpanel__section">
              {table.name} <span className="profile__count">
                {guestsAt(table.id).length}/{table.seats}
              </span>
            </h2>
            <button type="button" className="textbutton" onClick={() => onSelectTable(null)}>
              All tables
            </button>
          </div>
          <ul className="seated">
            {guestsAt(table.id).map((g) => {
              const rel = relationsOf(data, g.id)
              const withHere = rel.prefers.filter((p) => seating.assignments.get(p.guest.id) === table.id).length
              const apartHere = rel.apart.filter((a) => seating.assignments.get(a.guest.id) === table.id)
              return (
                <li key={g.id} className="seated__row">
                  <span className="seated__face" aria-hidden="true">
                    <GuestPortrait guestId={g.id} backdrop={backdropFor(g.householdId ?? g.id)} />
                  </span>
                  <span className="seated__who">
                    <span className="seated__name">{g.fullName}</span>
                    <span className="seated__meta">
                      {[
                        rel.household?.name,
                        g.requiresAccessibleSeating ? 'accessible seating' : null,
                        g.dietary.length ? g.dietary.join(', ') : null,
                        rel.prefers.length ? `${withHere}/${rel.prefers.length} companions here` : null,
                        apartHere.length ? `kept apart from ${apartHere.map((a) => a.guest.fullName).join(', ')}` : null,
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  </span>
                  <label className="seated__move">
                    <span className="visually-hidden">Move {g.fullName} to</span>
                    <select value={table.id} onChange={(e) => move(g.id, e.target.value as TableId | '')}>
                      {layout.tables.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.name}
                        </option>
                      ))}
                      <option value="">Unseat</option>
                    </select>
                  </label>
                </li>
              )
            })}
            {guestsAt(table.id).length === 0 && <li className="profile__none">No one is seated here.</li>}
          </ul>
        </section>
      ) : (
        <section aria-labelledby={`${uid}-tables`}>
          <h2 id={`${uid}-tables`} className="wpanel__section">
            Tables
          </h2>
          <ul className="tlist">
            {layout.tables.map((t) => {
              const n = check.occupancy.get(t.id) ?? 0
              return (
                <li key={t.id}>
                  <button type="button" className="tlist__item" onClick={() => onSelectTable(t.id)}>
                    <span className="tlist__shape" data-shape={t.shape} aria-hidden="true" />
                    <span className="tlist__name">{t.name}</span>
                    <span className="tlist__meta">
                      {n}/{t.seats}
                    </span>
                    <span className="tlist__bar" aria-hidden="true">
                      <span style={{ width: `${Math.min(100, (n / t.seats) * 100)}%` }} data-over={n > t.seats || undefined} />
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
          {unseated.length > 0 && (
            <div className="unseated">
              <p className="wpanel__small">Not seated: {unseated.length}</p>
              <ul className="seated">
                {unseated.map((g) => (
                  <li key={g.id} className="seated__row">
                    <span className="seated__face" aria-hidden="true">
                      <GuestPortrait guestId={g.id} backdrop={backdropFor(g.householdId ?? g.id)} />
                    </span>
                    <span className="seated__who">
                      <span className="seated__name">{g.fullName}</span>
                    </span>
                    <label className="seated__move">
                      <span className="visually-hidden">Seat {g.fullName} at</span>
                      <select value="" onChange={(e) => move(g.id, e.target.value as TableId | '')}>
                        <option value="">Seat at…</option>
                        {layout.tables.map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}

      <section aria-labelledby={`${uid}-pub`} className="publish">
        <h2 id={`${uid}-pub`} className="wpanel__section">
          Publish
        </h2>
        {server?.publication ? (
          <div className="publish__done" role="status">
            <strong>Published by the Baithak server</strong>
            <span>
              Publication #{server.publication.publication.sequence_number} ·{' '}
              {new Date(server.publication.publication.published_at).toLocaleString()} · event revision{' '}
              {server.publication.publication.event_revision}
              {server.publication.publication.plan_was_stale ? ' · published while stale (acknowledged)' : ''}
            </span>
          </div>
        ) : server && server.planId && !seating.adjusted ? (
          <>
            <p className="wpanel__small">
              Publishing records this exact solver plan on the server as the event’s official arrangement.
            </p>
            <button type="button" className="primebutton" disabled={busy} onClick={() => void publish(false)}>
              {busy ? 'Publishing…' : 'Publish this plan'}
            </button>
            {needsAck && (
              <button type="button" className="ghostbutton" disabled={busy} onClick={() => void publish(true)}>
                Publish anyway (acknowledge stale)
              </button>
            )}
          </>
        ) : server && seating.adjusted ? (
          <p className="wpanel__small">
            You moved guests by hand, so this is no longer the solver’s plan. The server has no endpoint for edited plans yet;
            run the solver again, or download this arrangement.
          </p>
        ) : server ? (
          <p className="wpanel__small">The solver produced no plan to publish.</p>
        ) : (
          <p className="wpanel__small">
            This is a browser preview. It has not been published and is not stored anywhere — publication needs a solver plan
            from the Baithak server.
          </p>
        )}
        {pubError && (
          <p className="field__error" role="alert">
            {pubError}
          </p>
        )}
        <button type="button" className="textbutton" onClick={exportCsv}>
          Download seating (CSV)
        </button>
      </section>
    </div>
  )
}
