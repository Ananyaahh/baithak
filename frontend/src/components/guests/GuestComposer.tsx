import { AnimatePresence, motion } from 'motion/react'
import { useId, useRef, useState } from 'react'

import {
  DIETARY_OPTIONS,
  GUEST_LIMITS,
  RSVP_LABELS,
  RSVP_STATUSES,
  cleanText,
  nameKey,
  newId,
  type GuestId,
  type GuestUniverseData,
  type Rsvp,
} from '../../state/guests/model'
import type { GuestAction } from '../../state/guests/reducer'
import {
  EMPTY_GUEST_INPUT,
  findHouseholdByName,
  guestToInput,
  membersOf,
  remainingGuestCapacity,
  validateGuestInput,
  type GuestInput,
  type GuestInputErrors,
} from '../../state/guests/rules'
import { ChoiceGroup } from '../form/ChoiceGroup'
import { TextField } from '../form/TextField'
import { Dialog } from './Dialog'
import { GuestPicker } from './GuestPicker'

interface GuestComposerProps {
  readonly data: GuestUniverseData
  readonly dispatch: (action: GuestAction) => void
  /** Guest being edited; omitted when adding a new guest. */
  readonly editId?: GuestId
  readonly onClose: () => void
  /** Called with the guest that was created or saved. */
  readonly onDone: (id: GuestId, message: string) => void
}

interface Step {
  readonly key: 'who' | 'care' | 'place' | 'connections'
  readonly title: string
  readonly lede: string
  readonly fields: readonly (keyof GuestInput)[]
}

const STEPS: readonly Step[] = [
  { key: 'who', title: 'Who', lede: 'A name, the party they arrive with, and whether they have replied.', fields: ['fullName', 'householdName', 'rsvp'] },
  { key: 'care', title: 'Care', lede: 'Anything the kitchen and the room should know.', fields: ['dietary', 'accessibilityNotes'] },
  { key: 'place', title: 'Place', lede: 'Where they would like to be, and anything worth remembering.', fields: ['preferredZone', 'notes'] },
  { key: 'connections', title: 'Connections', lede: 'Who they would like to sit with, and who they should be kept apart from.', fields: [] },
]

const RSVP_OPTIONS = RSVP_STATUSES.map((value) => ({ value, label: RSVP_LABELS[value] }))

/**
 * Refined, stepped guest creation and editing. Only the name is required;
 * every other step can be skipped. Relationships for a new guest are chosen
 * in the last step; for an existing guest they are edited in the profile.
 */
export function GuestComposer({ data, dispatch, editId, onClose, onDone }: GuestComposerProps) {
  const uid = useId()
  const editing = editId ? data.guests.find((g) => g.id === editId) : undefined
  const steps = editing ? STEPS.slice(0, 3) : STEPS
  const [step, setStep] = useState(0)
  const [input, setInput] = useState<GuestInput>(() =>
    editing ? guestToInput(editing, data.households) : EMPTY_GUEST_INPUT,
  )
  const [touched, setTouched] = useState<ReadonlySet<keyof GuestInput>>(new Set())
  const [attempted, setAttempted] = useState(false)
  const [otherDiet, setOtherDiet] = useState('')
  const [prefers, setPrefers] = useState<readonly GuestId[]>([])
  const [mutual, setMutual] = useState(true)
  const [apart, setApart] = useState<readonly GuestId[]>([])
  const [added, setAdded] = useState<readonly string[]>([])
  const nameRef = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null)

  const errors: GuestInputErrors = validateGuestInput(data, input, editId)
  const shown = (field: keyof GuestInput) => (attempted || touched.has(field) ? (errors[field] ?? null) : null)
  const set = <K extends keyof GuestInput>(field: K, value: GuestInput[K]) =>
    setInput((prev) => ({ ...prev, [field]: value }))
  const touch = (field: keyof GuestInput) => setTouched((prev) => new Set(prev).add(field))

  const capacity = remainingGuestCapacity(data)
  const household = findHouseholdByName(data, input.householdName)
  const householdNotice = !cleanText(input.householdName)
    ? null
    : household
      ? `Joins the ${household.name} (${membersOf(data, household.id).filter((m) => m.id !== editId).length} already)${household.seatTogether ? ', who are always seated together' : ''}.`
      : 'A new household will be created.'
  const zones = [...new Set(data.guests.map((g) => g.preferredZone).filter(Boolean))]
  const others = data.guests.filter((g) => g.id !== editId)
  const togetherMembers = household?.seatTogether ? new Set(membersOf(data, household.id).map((m) => m.id)) : new Set<string>()

  const firstInvalidStep = () => steps.findIndex((s) => s.fields.some((f) => errors[f]))

  const submit = (again: boolean) => {
    setAttempted(true)
    const bad = firstInvalidStep()
    if (bad !== -1) {
      setStep(bad)
      if (bad === 0) requestAnimationFrame(() => nameRef.current?.focus())
      return
    }
    const finalInput = { ...input, dietary: input.dietary }
    if (editing) {
      dispatch({ type: 'update-guest', id: editing.id, input: finalInput })
      onDone(editing.id, `${cleanText(input.fullName)} updated.`)
      return
    }
    if (capacity <= 0) return
    const id = newId('guest')
    dispatch({
      type: 'add-guests',
      origin: 'manual',
      guests: [{ ...finalInput, id }],
      companions: prefers.flatMap((p) => (mutual ? [[id, p] as const, [p, id] as const] : [[id, p] as const])),
      keepApart: apart.map((a) => [id, a] as const),
    })
    const name = cleanText(input.fullName)
    if (again) {
      setAdded((prev) => [...prev, name])
      setInput({ ...EMPTY_GUEST_INPUT, householdName: input.householdName, rsvp: input.rsvp })
      setTouched(new Set())
      setAttempted(false)
      setPrefers([])
      setApart([])
      setOtherDiet('')
      setStep(0)
      requestAnimationFrame(() => nameRef.current?.focus())
      return
    }
    onDone(id, `${name} added to the guest universe.`)
  }

  const toggleDiet = (item: string) => {
    const has = input.dietary.some((d) => nameKey(d) === nameKey(item))
    set('dietary', has ? input.dietary.filter((d) => nameKey(d) !== nameKey(item)) : [...input.dietary, item])
  }
  const addOtherDiet = () => {
    const item = cleanText(otherDiet).slice(0, GUEST_LIMITS.dietaryItem)
    if (!item) return
    if (!input.dietary.some((d) => nameKey(d) === nameKey(item))) set('dietary', [...input.dietary, item])
    setOtherDiet('')
  }
  const custom = input.dietary.filter((d) => !DIETARY_OPTIONS.some((o) => nameKey(o) === nameKey(d)))
  const current = steps[step]

  return (
    <Dialog
      eyebrow={editing ? 'Edit guest' : 'New guest'}
      title={editing ? editing.fullName : 'Welcome someone in'}
      onClose={onClose}
    >
      <form
        className="composer"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (step < steps.length - 1 && !errors.fullName) setStep(step + 1)
          else submit(false)
        }}
      >
        <nav className="composer__steps" aria-label="Guest details">
          {steps.map((s, i) => (
            <button
              key={s.key}
              type="button"
              className="composer__step"
              aria-current={i === step ? 'step' : undefined}
              data-invalid={attempted && s.fields.some((f) => errors[f]) ? true : undefined}
              onClick={() => setStep(i)}
            >
              <span className="composer__step-index" aria-hidden="true">
                {String(i + 1).padStart(2, '0')}
              </span>
              {s.title}
              <span className="visually-hidden">, step {i + 1} of {steps.length}</span>
            </button>
          ))}
        </nav>

        {added.length > 0 && (
          <p className="composer__added" role="status">
            Added {added.join(', ')}.
          </p>
        )}

        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={current.key}
            className="composer__body"
            initial={{ opacity: 0, x: 18 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: -18 }}
            transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
          >
            <p className="composer__lede">{current.lede}</p>

            {current.key === 'who' && (
              <>
                <TextField
                  id={`${uid}-name`}
                  label="Full name"
                  value={input.fullName}
                  onChange={(v) => set('fullName', v)}
                  onBlur={() => touch('fullName')}
                  error={shown('fullName')}
                  required
                  maxLength={GUEST_LIMITS.fullName}
                  autoComplete="off"
                  variant="display"
                  inputRef={(el) => {
                    nameRef.current = el
                  }}
                />
                <TextField
                  id={`${uid}-household`}
                  label="Household"
                  description="The party they arrive with. Leave empty for an independent guest."
                  value={input.householdName}
                  onChange={(v) => set('householdName', v)}
                  onBlur={() => touch('householdName')}
                  error={shown('householdName')}
                  notice={householdNotice}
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
                  legend="RSVP"
                  options={RSVP_OPTIONS}
                  value={input.rsvp}
                  onChange={(v) => set('rsvp', v ?? 'invited')}
                  error={shown('rsvp')}
                  required
                  layout="pills"
                />
              </>
            )}

            {current.key === 'care' && (
              <>
                <fieldset className="chips">
                  <legend className="chips__legend">
                    Dietary requirements <span className="field__optional">Optional</span>
                  </legend>
                  <div className="chips__list">
                    {DIETARY_OPTIONS.map((d) => (
                      <button
                        key={d}
                        type="button"
                        className="chip"
                        aria-pressed={input.dietary.some((x) => nameKey(x) === nameKey(d))}
                        onClick={() => toggleDiet(d)}
                      >
                        {d}
                      </button>
                    ))}
                    {custom.map((d) => (
                      <button key={d} type="button" className="chip" aria-pressed="true" onClick={() => toggleDiet(d)}>
                        {d}
                        <span className="visually-hidden"> (remove)</span>
                      </button>
                    ))}
                  </div>
                  <div className="chips__other">
                    <label className="visually-hidden" htmlFor={`${uid}-diet-other`}>
                      Another dietary requirement
                    </label>
                    <input
                      id={`${uid}-diet-other`}
                      className="chips__input"
                      value={otherDiet}
                      maxLength={GUEST_LIMITS.dietaryItem}
                      placeholder="Something else…"
                      onChange={(e) => setOtherDiet(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault()
                          addOtherDiet()
                        }
                      }}
                    />
                    <button type="button" className="textbutton" onClick={addOtherDiet} disabled={!cleanText(otherDiet)}>
                      Add
                    </button>
                  </div>
                  {shown('dietary') && <p className="field__error">{shown('dietary')}</p>}
                </fieldset>

                <label className="switch">
                  <input
                    type="checkbox"
                    checked={input.requiresAccessibleSeating}
                    onChange={(e) => set('requiresAccessibleSeating', e.target.checked)}
                  />
                  <span className="switch__track" aria-hidden="true" />
                  <span className="switch__text">
                    Requires accessible seating
                    <span className="switch__hint">They will only be seated at an accessible table.</span>
                  </span>
                </label>

                <TextField
                  id={`${uid}-access`}
                  label="Accessibility notes"
                  description="Step-free access, hearing, sight, mobility — whatever helps."
                  value={input.accessibilityNotes}
                  onChange={(v) => set('accessibilityNotes', v)}
                  onBlur={() => touch('accessibilityNotes')}
                  error={shown('accessibilityNotes')}
                  multiline
                  rows={2}
                  maxLength={GUEST_LIMITS.accessibilityNotes}
                  showCount
                />
              </>
            )}

            {current.key === 'place' && (
              <>
                <TextField
                  id={`${uid}-zone`}
                  label="Preferred seating zone"
                  description="Zones are defined when the venue is laid out; this label is kept with the guest until then."
                  value={input.preferredZone}
                  onChange={(v) => set('preferredZone', v)}
                  onBlur={() => touch('preferredZone')}
                  error={shown('preferredZone')}
                  maxLength={GUEST_LIMITS.preferredZone}
                  placeholder="e.g. Near the stage"
                  list={`${uid}-zones`}
                  autoComplete="off"
                />
                <datalist id={`${uid}-zones`}>
                  {zones.map((z) => (
                    <option key={z} value={z} />
                  ))}
                </datalist>
                <TextField
                  id={`${uid}-notes`}
                  label="Notes"
                  value={input.notes}
                  onChange={(v) => set('notes', v)}
                  onBlur={() => touch('notes')}
                  error={shown('notes')}
                  multiline
                  rows={3}
                  maxLength={GUEST_LIMITS.notes}
                  showCount
                />
              </>
            )}

            {current.key === 'connections' && (
              <div className="composer__pickers">
                <GuestPicker
                  label="Prefers to sit with"
                  guests={others}
                  households={data.households}
                  selected={prefers}
                  onToggle={(id) => setPrefers((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]))}
                  disabledReason={(id) => (apart.includes(id) ? 'Chosen to keep apart' : null)}
                  maxVisible={30}
                />
                {prefers.length > 0 && (
                  <label className="check">
                    <input type="checkbox" checked={mutual} onChange={(e) => setMutual(e.target.checked)} />
                    <span>The wish is mutual — they would like to sit with this guest too</span>
                  </label>
                )}
                <GuestPicker
                  label="Keep apart from"
                  guests={others}
                  households={data.households}
                  selected={apart}
                  onToggle={(id) => setApart((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]))}
                  disabledReason={(id) =>
                    prefers.includes(id)
                      ? 'Chosen to sit with'
                      : togetherMembers.has(id)
                        ? 'In a household seated together'
                        : null
                  }
                  maxVisible={30}
                />
              </div>
            )}
          </motion.div>
        </AnimatePresence>

        {!editing && capacity <= 0 && (
          <p className="field__error" role="alert">
            The guest list has reached the {GUEST_LIMITS.guests}-guest limit for an event.
          </p>
        )}

        <footer className="composer__foot">
          <button
            type="button"
            className="textbutton"
            onClick={() => setStep(step - 1)}
            disabled={step === 0}
          >
            ← Back
          </button>
          <div className="composer__actions">
            {step < steps.length - 1 && (
              <button type="submit" className="ghostbutton">
                Next — {steps[step + 1].title}
              </button>
            )}
            {!editing && (
              <button type="button" className="ghostbutton" onClick={() => submit(true)} disabled={capacity <= 0}>
                Add, then another
              </button>
            )}
            <button
              type="button"
              className="primebutton"
              onClick={() => submit(false)}
              disabled={!editing && capacity <= 0}
            >
              {editing ? 'Save changes' : 'Add guest'}
            </button>
          </div>
        </footer>
      </form>
    </Dialog>
  )
}
