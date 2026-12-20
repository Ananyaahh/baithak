import { useId, useRef, useState } from 'react'

import { CSV_TEMPLATE, readCsvFile, type CsvResult, type HouseholdSuggestion } from '../../state/guests/csv'
import { RSVP_LABELS, type GuestUniverseData } from '../../state/guests/model'
import type { GuestAction } from '../../state/guests/reducer'
import { Dialog } from './Dialog'

interface CsvImportDialogProps {
  readonly data: GuestUniverseData
  readonly dispatch: (action: GuestAction) => void
  readonly onClose: () => void
  readonly onDone: (message: string) => void
}

type Decision = 'confirmed' | 'dismissed'

/**
 * Import a guest list from CSV or .xlsx. The file is read in the browser only.
 * Nothing is imported until the organizer has reviewed what will be added and
 * skipped, and suggested households take effect only once confirmed.
 */
export function CsvImportDialog({ data, dispatch, onClose, onDone }: CsvImportDialogProps) {
  const uid = useId()
  const input = useRef<HTMLInputElement>(null)
  const [result, setResult] = useState<CsvResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [over, setOver] = useState(false)
  const [decisions, setDecisions] = useState<ReadonlyMap<string, Decision>>(new Map())

  const choose = async (file: File | undefined) => {
    if (!file) return
    setBusy(true)
    setResult(await readCsvFile(data, file))
    setDecisions(new Map())
    setBusy(false)
  }
  const decide = (id: string, d: Decision | null) =>
    setDecisions((m) => {
      const next = new Map(m)
      if (d) next.set(id, d)
      else next.delete(id)
      return next
    })

  const template = `data:text/csv;charset=utf-8,${encodeURIComponent(CSV_TEMPLATE)}`
  const plan = result?.ok ? result.plan : null
  const relations = plan ? plan.companions.length + plan.keepApart.length : 0
  // Confirmed suggestions name the household of their guests; nothing else changes.
  const confirmedName = new Map<string, string>()
  for (const sg of plan?.suggestions ?? [])
    if (decisions.get(sg.id) === 'confirmed') for (const id of sg.guestIds) confirmedName.set(id, sg.name)
  const guestsToImport = plan ? plan.guests.map((g) => (confirmedName.has(g.id) ? { ...g, householdName: confirmedName.get(g.id) ?? '' } : g)) : []
  const nameOf = new Map(plan?.guests.map((g) => [g.id, g.fullName]))
  const open = plan ? plan.suggestions.filter((sg) => !decisions.has(sg.id)).length : 0

  return (
    <Dialog eyebrow="Import" title="Bring in a guest list" onClose={onClose} wide>
      <div className="csv">
        {!plan && (
          <>
            <label
              className="csv__drop"
              data-over={over || undefined}
              onDragOver={(e) => {
                e.preventDefault()
                setOver(true)
              }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => {
                e.preventDefault()
                setOver(false)
                void choose(e.dataTransfer.files[0])
              }}
            >
              <input
                ref={input}
                id={`${uid}-file`}
                className="visually-hidden"
                type="file"
                accept=".csv,text/csv,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                onChange={(e) => {
                  void choose(e.target.files?.[0])
                  e.target.value = ''
                }}
              />
              <span className="csv__drop-title">{busy ? 'Reading…' : 'Choose a CSV or Excel file'}</span>
              <span className="csv__drop-hint">
                or drop it here · .csv up to 1 MB, .xlsx up to 2 MB (first sheet) · read only on this device
              </span>
            </label>

            {result && !result.ok && (
              <p className="csv__error" role="alert">
                <strong>{result.fileName}:</strong> {result.error}
              </p>
            )}

            <div className="csv__format">
              <h3 className="csv__format-title">Columns</h3>
              <p>
                The first row must name the columns. <strong>Full name</strong> is required; everything else is
                optional: Household, RSVP (Invited, Confirmed or Declined), Dietary, Accessible seating (Yes/No),
                Accessibility notes, Preferred zone, Notes, Prefers to sit with, Keep apart from.
              </p>
              <p>
                Separate several values in one cell with a semicolon. Relationships are matched by full name, within
                the file or against guests already here.
              </p>
              <p>
                An optional <strong>Address</strong> or <strong>Invitation</strong> column lets Baithak{' '}
                <em>suggest</em> households for guests who share one. You confirm or dismiss each suggestion; surnames
                are never used, and the column is not kept.
              </p>
              <p className="csv__future">
                Coming later: RSVP links, so guests can confirm their own party. Not available in this version.
              </p>
              <a className="textbutton" href={template} download="baithak-guest-template.csv">
                Download a template
              </a>
            </div>
          </>
        )}

        {plan && result?.ok && (
          <>
            <p className="csv__summary" role="status">
              <span className="csv__file">{result.fileName}</span>
              <span>
                <strong>{plan.guests.length}</strong> {plan.guests.length === 1 ? 'guest' : 'guests'} ready
              </span>
              {relations > 0 && (
                <span>
                  <strong>{relations}</strong> {relations === 1 ? 'relationship' : 'relationships'}
                </span>
              )}
              {plan.skipped.length > 0 && (
                <span className="csv__warn">
                  <strong>{plan.skipped.length}</strong> skipped
                </span>
              )}
              {plan.warnings.length > 0 && (
                <span>
                  <strong>{plan.warnings.length}</strong> {plan.warnings.length === 1 ? 'note' : 'notes'}
                </span>
              )}
            </p>

            {plan.guests.length > 0 && (
              <div className="csv__table-wrap">
                <table className="csv__table">
                  <caption className="visually-hidden">Guests to be imported</caption>
                  <thead>
                    <tr>
                      <th scope="col">Name</th>
                      <th scope="col">Household</th>
                      <th scope="col">RSVP</th>
                      <th scope="col">Needs</th>
                    </tr>
                  </thead>
                  <tbody>
                    {guestsToImport.slice(0, 8).map((g) => (
                      <tr key={g.id}>
                        <td>{g.fullName}</td>
                        <td>{g.householdName || '—'}</td>
                        <td>{RSVP_LABELS[g.rsvp]}</td>
                        <td>
                          {[g.requiresAccessibleSeating ? 'Accessible seating' : '', ...g.dietary].filter(Boolean).join(', ') || '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {plan.guests.length > 8 && <p className="csv__more">…and {plan.guests.length - 8} more.</p>}
              </div>
            )}

            {plan.suggestions.length > 0 && (
              <section className="suggest" aria-labelledby={`${uid}-suggest`}>
                <h3 id={`${uid}-suggest`} className="csv__format-title">
                  Suggested households <span className="suggest__count">{open > 0 ? `${open} to review` : 'all reviewed'}</span>
                </h3>
                <p className="suggest__lede">
                  These guests share an address or invitation in your file. Nothing is grouped unless you confirm it. A
                  household keeps its members together in the guest list; seating them at one table stays a separate
                  choice you make on the household.
                </p>
                <ul className="suggest__list">
                  {plan.suggestions.map((sg) => (
                    <SuggestionRow key={sg.id} sg={sg} names={sg.guestIds.map((id) => nameOf.get(id) ?? '')} decision={decisions.get(sg.id) ?? null} onDecide={(d) => decide(sg.id, d)} />
                  ))}
                </ul>
              </section>
            )}

            {(plan.skipped.length > 0 || plan.warnings.length > 0 || plan.ignoredColumns.length > 0) && (
              <details className="csv__issues" open={plan.guests.length === 0 || undefined}>
                <summary>Review skipped rows and notes</summary>
                <ul>
                  {plan.skipped.map((s, i) => (
                    <li key={`s${i}`} data-kind="skipped">
                      Line {s.line} · {s.name} — skipped: {s.message}
                    </li>
                  ))}
                  {plan.warnings.map((w, i) => (
                    <li key={`w${i}`}>
                      Line {w.line} · {w.name} — {w.message}
                    </li>
                  ))}
                  {plan.ignoredColumns.length > 0 && <li>Ignored columns: {plan.ignoredColumns.join(', ')}</li>}
                </ul>
              </details>
            )}

            <footer className="composer__foot">
              <button
                type="button"
                className="textbutton"
                onClick={() => {
                  setResult(null)
                  requestAnimationFrame(() => input.current?.focus())
                }}
              >
                ← Choose another file
              </button>
              <button
                type="button"
                className="primebutton"
                disabled={plan.guests.length === 0}
                onClick={() => {
                  dispatch({
                    type: 'add-guests',
                    origin: 'csv',
                    guests: guestsToImport,
                    companions: plan.companions,
                    keepApart: plan.keepApart,
                  })
                  const grouped = plan.suggestions.filter((sg) => decisions.get(sg.id) === 'confirmed').length
                  onDone(
                    `${plan.guests.length} ${plan.guests.length === 1 ? 'guest' : 'guests'} imported from ${result.fileName}` +
                      (grouped > 0 ? `, with ${grouped} confirmed ${grouped === 1 ? 'household' : 'households'}.` : '.'),
                  )
                }}
              >
                {plan.guests.length === 0 ? 'Nothing to import' : `Import ${plan.guests.length} ${plan.guests.length === 1 ? 'guest' : 'guests'}`}
              </button>
            </footer>
          </>
        )}
      </div>
    </Dialog>
  )
}

function SuggestionRow({
  sg,
  names,
  decision,
  onDecide,
}: {
  readonly sg: HouseholdSuggestion
  readonly names: readonly string[]
  readonly decision: Decision | null
  readonly onDecide: (d: Decision | null) => void
}) {
  return (
    <li className="suggest__item" data-decision={decision ?? 'open'}>
      <div className="suggest__body">
        <p className="suggest__names">{names.join(' · ')}</p>
        <p className="suggest__why">
          <span className="suggest__tag">{decision === 'confirmed' ? 'Confirmed' : 'Suggestion'}</span> Same {sg.basis === 'address' ? 'address' : 'invitation'}: “{sg.evidence}”
        </p>
      </div>
      <div className="suggest__actions">
        {decision === null ? (
          <>
            <button type="button" className="ghostbutton" onClick={() => onDecide('confirmed')}>
              Confirm household
            </button>
            <button type="button" className="textbutton" onClick={() => onDecide('dismissed')}>
              Not a household
            </button>
          </>
        ) : (
          <>
            <span className="suggest__state">{decision === 'confirmed' ? `Confirmed as “${sg.name}”` : 'Dismissed'}</span>
            <button type="button" className="textbutton" onClick={() => onDecide(null)}>
              Undo
            </button>
          </>
        )}
      </div>
    </li>
  )
}
