import { useEffect, useId, useRef, useState } from 'react'

import type { EventDraft } from '../../state/eventDraft'
import type { GuestId, GuestUniverseData } from '../../state/guests/model'
import { arrangePreview } from '../../state/seating/arrange'
import {
  ApiError,
  checkServer,
  createRun,
  currentRevisionFrom,
  parseConnection,
  type ServerConnection,
} from '../../state/seating/api'
import { buildSeed, downloadText } from '../../state/seating/exportSeed'
import { checkSeating, inputSignature, type SeatingResult } from '../../state/seating/model'
import { readiness } from '../../state/seating/readiness'
import type { TableId, VenueLayout } from '../../state/venue/model'
import { ResultSummary } from './ResultSummary'

type Engine = 'server' | 'preview'

interface OptimizePanelProps {
  readonly draft: EventDraft
  readonly data: GuestUniverseData
  readonly layout: VenueLayout
  readonly includeInvited: boolean
  readonly onIncludeInvited: (v: boolean) => void
  readonly seating: SeatingResult | null
  readonly onResult: (r: SeatingResult) => void
  readonly connection: ServerConnection | null
  readonly onConnection: (c: ServerConnection | null) => void
  readonly revision: number | null
  readonly onRevision: (r: number) => void
  readonly onReplay: () => void
  readonly onContinue: () => void
  readonly onAnnounce: (text: string) => void
}

/** Page 5: a concise readiness review, then the optimization itself. */
export function OptimizePanel(props: OptimizePanelProps) {
  const { draft, data, layout, includeInvited, onIncludeInvited, seating, onResult, connection, onConnection, revision, onRevision, onAnnounce } = props
  const uid = useId()
  const [engine, setEngine] = useState<Engine>(connection ? 'server' : 'preview')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [suggestedRevision, setSuggestedRevision] = useState<number | null>(null)
  const [health, setHealth] = useState<string | null>(null)
  const [showHow, setShowHow] = useState(false)
  const resultRef = useRef<HTMLElement>(null)
  const resultAt = seating?.createdAt
  // Bring a fresh result into view inside the panel.
  useEffect(() => {
    if (resultAt === undefined) return
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    resultRef.current?.scrollIntoView({ block: 'start', behavior: reduce ? 'auto' : 'smooth' })
  }, [resultAt])
  const r = readiness(data, layout, includeInvited)
  const check = seating ? checkSeating(data, layout, seating.assignments, seating.includeInvited) : null

  const runPreview = () => {
    const assignments = arrangePreview(data, layout, includeInvited)
    onResult({ kind: 'preview', assignments, includeInvited, createdAt: Date.now(), adjusted: false, server: null, inputKey: inputSignature(data, layout) })
    const c = checkSeating(data, layout, assignments, includeInvited)
    onAnnounce(
      c.violations.length === 0
        ? `Preview arranged: ${c.seated} guests seated, every hard rule holds.`
        : `Preview arranged with ${c.violations.length} rule ${c.violations.length === 1 ? 'issue' : 'issues'} — see the review.`,
    )
  }

  const runServer = async () => {
    if (!connection || revision === null) return
    setBusy(true)
    setError(null)
    setSuggestedRevision(null)
    try {
      const run = await createRun(connection, revision, includeInvited)
      const plan = run.plans[0] ?? null
      const assignments = new Map<GuestId, TableId>()
      let unmatched = 0
      for (const a of plan?.assignments ?? []) {
        const g = connection.guests[a.guest_id]
        const t = connection.tables[a.table_id]
        if (g && t && data.guests.some((x) => x.id === g) && layout.tables.some((x) => x.id === t)) assignments.set(g, t)
        else unmatched++
      }
      onResult({
        kind: 'server',
        assignments,
        includeInvited,
        createdAt: Date.now(),
        adjusted: false,
        server: { connection, run, planId: plan?.id ?? null, publication: null, unmatched },
        inputKey: inputSignature(data, layout),
      })
      onAnnounce(
        run.status === 'FAILED'
          ? `The solver run failed (${run.failure_code}).`
          : `Solver finished: ${run.solver_status}${plan ? `, ${plan.assignments.length} guests placed` : ', no plan'}.`,
      )
    } catch (e) {
      const current = currentRevisionFrom(e)
      if (current !== null) {
        setSuggestedRevision(current)
        setError(`The server event is at revision ${current}, not ${revision}. It changed since the connection file was written.`)
      } else setError(e instanceof ApiError ? `${e.message}${e.code !== 'unreachable' ? ` (${e.code})` : ''}` : 'The request failed.')
    } finally {
      setBusy(false)
    }
  }

  const loadConnection = async (file: File) => {
    const parsed = parseConnection(await file.text())
    if (typeof parsed === 'string') {
      setError(parsed)
      return
    }
    const known = Object.values(parsed.guests).filter((id) => data.guests.some((g) => g.id === id)).length
    onConnection(parsed)
    onRevision(parsed.revision)
    setError(null)
    setEngine('server')
    onAnnounce(
      `Connected to “${parsed.event_name}”. ${known} of ${Object.keys(parsed.guests).length} server guests match this draft.`,
    )
  }

  const canRun = r.blockers.length === 0 && !busy && (engine === 'preview' || (connection !== null && revision !== null))

  return (
    <div className="opanel">
      <header className="wpanel__head">
        <p className="wpanel__eyebrow">Stage IV</p>
        <h1 className="wpanel__title" tabIndex={-1} id="workspace-title">
          Optimize the seating
        </h1>
        <p className="wpanel__lede">A last look at what the arrangement must honour, then let Baithak seat everyone.</p>
      </header>

      <section aria-labelledby={`${uid}-ready`}>
        <h2 id={`${uid}-ready`} className="wpanel__section">
          Readiness
        </h2>
        <dl className="ready">
          <div>
            <dt>Guests to seat</dt>
            <dd>
              {r.included}
              <span>
                {r.confirmed} confirmed{includeInvited ? ` + ${r.invited} not yet replied` : ''}
              </span>
            </dd>
          </div>
          <div>
            <dt>Tables · seats</dt>
            <dd>
              {r.tables} · {r.seats}
              <span>{r.accessibleTables} accessible</span>
            </dd>
          </div>
          <div>
            <dt>Hard rules</dt>
            <dd>
              {r.requiredHouseholds + r.keepApart + (r.accessibleGuests > 0 ? 1 : 0)}
              <span>
                {r.requiredHouseholds} households together · {r.keepApart} kept apart · {r.accessibleGuests} accessible needs
              </span>
            </dd>
          </div>
          <div>
            <dt>Soft preferences</dt>
            <dd>
              {r.companionPairs + r.zonePrefs}
              <span>
                {r.companionPairs} companion pairs · {r.zonePrefs} preferred zones
              </span>
            </dd>
          </div>
        </dl>
        <label className="check">
          <input type="checkbox" checked={includeInvited} onChange={(e) => onIncludeInvited(e.target.checked)} />
          <span>Also seat guests who have not replied ({r.invited})</span>
        </label>
        {r.blockers.length > 0 && (
          <ul className="ready__list" data-tone="block" aria-label="Must be resolved">
            {r.blockers.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        )}
        {r.notes.length > 0 && (
          <ul className="ready__list" aria-label="Good to know">
            {r.notes.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby={`${uid}-engine`}>
        <h2 id={`${uid}-engine`} className="wpanel__section">
          Arrange with
        </h2>
        <div className="segmented segmented--wide" role="group" aria-label="Arrange with">
          <button type="button" aria-pressed={engine === 'server'} onClick={() => setEngine('server')}>
            Baithak solver
          </button>
          <button type="button" aria-pressed={engine === 'preview'} onClick={() => setEngine('preview')}>
            Browser preview
          </button>
        </div>

        {engine === 'preview' ? (
          <p className="wpanel__small">
            Arranges your current draft instantly in this browser with a simple rule-following heuristic. Useful for a
            first look; it is labelled as a preview and is never presented as a solver result.
          </p>
        ) : (
          <div className="server">
            <p className="wpanel__small">
              The CP-SAT solver runs on the Baithak server. The server cannot yet receive guests or tables from this app,
              so an event is created there from your exported draft, and a connection file links the two.
            </p>
            {connection ? (
              <div className="server__conn">
                <p>
                  <strong>{connection.event_name}</strong>
                  <span>
                    event {connection.event_id.slice(0, 8)} · revision {revision ?? connection.revision}
                  </span>
                </p>
                <button type="button" className="textbutton" onClick={() => onConnection(null)}>
                  Disconnect
                </button>
              </div>
            ) : (
              <label className="ghostbutton server__file">
                Load connection file
                <input
                  type="file"
                  accept=".json,application/json"
                  className="visually-hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) void loadConnection(f)
                    e.target.value = ''
                  }}
                />
              </label>
            )}
            <div className="server__tools">
              <button
                type="button"
                className="textbutton"
                onClick={() => {
                  downloadText('baithak-seed.json', JSON.stringify(buildSeed(draft, data, layout), null, 2))
                  onAnnounce('Draft exported as baithak-seed.json.')
                }}
              >
                Export draft for the server
              </button>
              <button
                type="button"
                className="textbutton"
                onClick={async () => {
                  setHealth('Checking…')
                  try {
                    const h = await checkServer()
                    setHealth(h.ready ? 'Server ready · database connected' : 'Server up · database unavailable')
                  } catch (e) {
                    setHealth(e instanceof ApiError ? e.message : 'Server unreachable')
                  }
                }}
              >
                Check server
              </button>
              <button type="button" className="textbutton" aria-expanded={showHow} onClick={() => setShowHow((v) => !v)}>
                How to connect
              </button>
            </div>
            {health && (
              <p className="server__health" role="status">
                {health}
              </p>
            )}
            {showHow && (
              <ol className="server__how">
                <li>Export the draft (above).</li>
                <li>
                  In <code>backend/</code>, create a separate demo database and seed it:
                  <code>
                    BAITHAK_DATABASE_URL=sqlite:////tmp/baithak-demo.db .venv/bin/alembic upgrade head
                  </code>
                  <code>
                    .venv/bin/python ../frontend/tools/seed_server_event.py --database-url sqlite:////tmp/baithak-demo.db
                    ~/Downloads/baithak-seed.json ~/Downloads/baithak-connection.json
                  </code>
                </li>
                <li>
                  Start the API on that database with <code>BAITHAK_LOCAL_ORGANIZER_HEADER_ENABLED=true</code> (docs/api.md
                  §0.1).
                </li>
                <li>Load the connection file here. Later edits in this app are not sent to the server.</li>
              </ol>
            )}
          </div>
        )}
      </section>

      {error && (
        <div className="opanel__error" role="alert">
          <p>{error}</p>
          {suggestedRevision !== null && (
            <button
              type="button"
              className="textbutton"
              onClick={() => {
                onRevision(suggestedRevision)
                setError(null)
                setSuggestedRevision(null)
              }}
            >
              Use revision {suggestedRevision}
            </button>
          )}
        </div>
      )}

      <button
        type="button"
        className="primebutton opanel__go"
        disabled={!canRun}
        onClick={() => (engine === 'preview' ? runPreview() : void runServer())}
      >
        {busy ? 'The solver is working…' : engine === 'preview' ? 'Arrange a preview' : 'Optimize seating'}
      </button>
      {busy && <div className="opanel__progress" role="progressbar" aria-label="Solving" />}

      {seating && check && (
        <section aria-labelledby={`${uid}-result`} className="opanel__result" ref={resultRef}>
          <h2 id={`${uid}-result`} className="wpanel__section">
            Result
          </h2>
          <ResultSummary result={seating} check={check} />
          <div className="opanel__next">
            <button type="button" className="textbutton" onClick={props.onReplay}>
              Watch again
            </button>
            <button type="button" className="primebutton" onClick={props.onContinue}>
              Review the arrangement →
            </button>
          </div>
        </section>
      )}
    </div>
  )
}
