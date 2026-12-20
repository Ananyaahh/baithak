import { useId, useState } from 'react'

import {
  GUEST_LIMITS,
  RSVP_LABELS,
  RSVP_STATUSES,
  cleanText,
  nameKey,
  newId,
  type GuestUniverseData,
  type Rsvp,
} from '../../state/guests/model'
import type { GuestAction } from '../../state/guests/reducer'
import { EMPTY_GUEST_INPUT, findDuplicate, findHouseholdByName, remainingGuestCapacity } from '../../state/guests/rules'
import { ChoiceGroup } from '../form/ChoiceGroup'
import { TextField } from '../form/TextField'
import { Dialog } from './Dialog'

interface BulkAddDialogProps {
  readonly data: GuestUniverseData
  readonly dispatch: (action: GuestAction) => void
  readonly onClose: () => void
  readonly onDone: (message: string) => void
}

type LineStatus = { readonly name: string; readonly ok: true } | { readonly name: string; readonly ok: false; readonly reason: string }

const RSVP_OPTIONS = RSVP_STATUSES.map((value) => ({ value, label: RSVP_LABELS[value] }))

/** Add several guests at once: one name per line, with a shared household and RSVP. */
export function BulkAddDialog({ data, dispatch, onClose, onDone }: BulkAddDialogProps) {
  const uid = useId()
  const [text, setText] = useState('')
  const [householdName, setHouseholdName] = useState('')
  const [rsvp, setRsvp] = useState<Rsvp>('invited')
  const [attempted, setAttempted] = useState(false)

  let capacity = remainingGuestCapacity(data)
  const seen = new Set<string>()
  const lines: LineStatus[] = []
  for (const raw of text.split(/\r?\n/)) {
    const name = cleanText(raw)
    if (!name) continue
    const key = nameKey(name)
    if (name.length > GUEST_LIMITS.fullName) lines.push({ name: `${name.slice(0, 40)}…`, ok: false, reason: 'Too long' })
    else if (findDuplicate(data, name)) lines.push({ name, ok: false, reason: 'Already on the list' })
    else if (seen.has(key)) lines.push({ name, ok: false, reason: 'Repeated above' })
    else if (capacity <= 0) lines.push({ name, ok: false, reason: 'Guest limit reached' })
    else {
      lines.push({ name, ok: true })
      capacity -= 1
    }
    seen.add(key)
  }
  const ready = lines.filter((l) => l.ok)
  const household = findHouseholdByName(data, householdName)
  const error = attempted && ready.length === 0 ? 'Enter at least one new guest, one name per line.' : null

  const submit = () => {
    setAttempted(true)
    if (ready.length === 0) return
    dispatch({
      type: 'add-guests',
      origin: 'manual',
      guests: ready.map((l) => ({ ...EMPTY_GUEST_INPUT, id: newId('guest'), fullName: l.name, householdName, rsvp })),
    })
    onDone(`${ready.length} ${ready.length === 1 ? 'guest' : 'guests'} added.`)
  }

  return (
    <Dialog eyebrow="Several guests" title="A few names at once" onClose={onClose} wide>
      <form
        className="bulk"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <div className="bulk__grid">
          <div className="bulk__entry">
            <TextField
              id={`${uid}-names`}
              label="Names"
              description="One guest per line. Details can be added to each guest afterwards."
              value={text}
              onChange={setText}
              error={error}
              required
              multiline
              rows={9}
              placeholder={'Ada Example\nBen Example'}
            />
            <TextField
              id={`${uid}-household`}
              label="Household for all of them"
              description="Leave empty if they are not one party."
              value={householdName}
              onChange={setHouseholdName}
              notice={
                cleanText(householdName)
                  ? household
                    ? `They will join the ${household.name}.`
                    : 'A new household will be created.'
                  : null
              }
              maxLength={GUEST_LIMITS.householdName}
              list={`${uid}-households`}
              autoComplete="off"
            />
            <datalist id={`${uid}-households`}>
              {data.households.map((h) => (
                <option key={h.id} value={h.name} />
              ))}
            </datalist>
            <ChoiceGroup<Rsvp>
              name={`${uid}-rsvp`}
              legend="RSVP for all of them"
              options={RSVP_OPTIONS}
              value={rsvp}
              onChange={(v) => setRsvp(v ?? 'invited')}
              required
              layout="pills"
            />
          </div>

          <section className="bulk__preview" aria-labelledby={`${uid}-preview`}>
            <h3 id={`${uid}-preview`} className="bulk__preview-title">
              {lines.length === 0 ? 'Preview' : `${ready.length} ready${lines.length > ready.length ? ` · ${lines.length - ready.length} skipped` : ''}`}
            </h3>
            {lines.length === 0 ? (
              <p className="bulk__empty">Names appear here as you type.</p>
            ) : (
              <ol className="bulk__lines">
                {lines.map((l, i) => (
                  <li key={`${l.name}-${i}`} data-ok={l.ok || undefined}>
                    <span className="bulk__name">{l.name}</span>
                    {!l.ok && <span className="bulk__reason">{l.reason}</span>}
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>

        <footer className="composer__foot">
          <button type="button" className="textbutton" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="primebutton">
            {ready.length > 1 ? `Add ${ready.length} guests` : 'Add guest'}
          </button>
        </footer>
      </form>
    </Dialog>
  )
}
