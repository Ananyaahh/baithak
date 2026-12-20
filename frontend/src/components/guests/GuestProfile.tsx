import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'

import {
  GUEST_LIMITS,
  RSVP_LABELS,
  RSVP_STATUSES,
  type GuestId,
  type GuestUniverseData,
  type Rsvp,
} from '../../state/guests/model'
import { relationsOf, type GuestAction } from '../../state/guests/reducer'
import {
  RELATION_KINDS,
  relationshipError,
  seatTogetherConflict,
  suggestHouseholdName,
  type RelationKind,
} from '../../state/guests/rules'
import type { ConnectDraft } from '../../universe/view'
import { ChoiceGroup } from '../form/ChoiceGroup'
import { GuestPicker } from './GuestPicker'

interface GuestProfileProps {
  readonly data: GuestUniverseData
  readonly dispatch: (action: GuestAction) => void
  readonly guestId: GuestId
  readonly connect: ConnectDraft | null
  readonly onConnectChange: (draft: ConnectDraft | null) => void
  readonly onEdit: () => void
  readonly onClose: () => void
  readonly onSelect: (id: GuestId) => void
  readonly onAnnounce: (message: string) => void
  /** Optional header media, such as the guest's portrait. */
  readonly media?: ReactNode
}

const RSVP_OPTIONS = RSVP_STATUSES.map((value) => ({ value, label: RSVP_LABELS[value] }))

function sentence(kind: RelationKind, source: string, target: string, household: string | null, mutual: boolean) {
  switch (kind) {
    case 'prefer':
      return mutual ? `${source} and ${target} would like to sit together.` : `${source} would like to sit with ${target}.`
    case 'apart':
      return `${source} and ${target} will never share a table.`
    case 'household':
      return household ? `${target} will join the ${household}.` : `${source} and ${target} will form a new household.`
    case 'together':
      return household
        ? `${target} will join the ${household}, which will always be seated at one table.`
        : `${source} and ${target} will form a household that is always seated at one table.`
  }
}

/** Detailed profile of the selected guest, with relationship editing. */
export function GuestProfile({
  data,
  dispatch,
  guestId,
  connect,
  onConnectChange,
  onEdit,
  onClose,
  onSelect,
  onAnnounce,
  media,
}: GuestProfileProps) {
  const uid = useId()
  const heading = useRef<HTMLHeadingElement>(null)
  const [confirmRemove, setConfirmRemove] = useState(false)
  const [householdName, setHouseholdName] = useState('')
  const [renaming, setRenaming] = useState<string | null>(null)
  const [blocked, setBlocked] = useState<string | null>(null)
  const guest = data.guests.find((g) => g.id === guestId)

  // The page keys this component by guest, so local state resets per guest.
  useEffect(() => {
    heading.current?.focus({ preventScroll: true })
  }, [])

  if (!guest) return null
  const rel = relationsOf(data, guest.id)
  const target = connect?.targetId ? data.guests.find((g) => g.id === connect.targetId) : undefined
  const error = connect && target ? relationshipError(data, connect.kind, guest.id, target.id, { mutual: connect.mutual }) : null
  const total = rel.prefers.length + rel.wishedBy.length + rel.apart.length + rel.householdMembers.length
  /** Relationships deleted with the guest (household membership is not a separate record). */
  const removable = rel.prefers.length + rel.wishedBy.length + rel.apart.length

  const create = () => {
    if (!connect || !target || error) return
    const newHousehold = rel.household ? null : householdName.trim() || suggestHouseholdName(guest.fullName)
    dispatch({
      type: 'add-relation',
      kind: connect.kind,
      sourceId: guest.id,
      targetId: target.id,
      mutual: connect.mutual,
      householdName: newHousehold ?? undefined,
    })
    onAnnounce(`Connection created. ${sentence(connect.kind, guest.fullName, target.fullName, rel.household?.name ?? null, connect.mutual)}`)
    onConnectChange(null)
    setHouseholdName('')
  }

  return (
    <div className="profile" data-media={media ? true : undefined}>
      {media}
      <header className="profile__head">
        <p className="profile__eyebrow">
          {rel.household ? rel.household.name : 'Independent guest'}
          {guest.origin === 'demo' && <span className="profile__demo">Demonstration</span>}
        </p>
        <h2 className="profile__name" ref={heading} tabIndex={-1}>
          {guest.fullName}
        </h2>
        <button type="button" className="profile__close" onClick={onClose}>
          <span aria-hidden="true">×</span>
          <span className="visually-hidden">Close profile</span>
        </button>
      </header>

      <ChoiceGroup<Rsvp>
        name={`${uid}-rsvp`}
        legend="RSVP"
        options={RSVP_OPTIONS}
        value={guest.rsvp}
        onChange={(v) => {
          if (!v) return
          dispatch({ type: 'set-rsvp', id: guest.id, rsvp: v })
          onAnnounce(`${guest.fullName}: ${RSVP_LABELS[v]}.`)
        }}
        layout="pills"
        required
      />

      <dl className="profile__facts">
        <div>
          <dt>Dietary</dt>
          <dd>{guest.dietary.length ? guest.dietary.join(', ') : <span className="profile__none">None noted</span>}</dd>
        </div>
        <div>
          <dt>Accessibility</dt>
          <dd>
            {guest.requiresAccessibleSeating && <span className="profile__flag">Accessible seating required</span>}
            {guest.accessibilityNotes && <span className="profile__para">{guest.accessibilityNotes}</span>}
            {!guest.requiresAccessibleSeating && !guest.accessibilityNotes && <span className="profile__none">None noted</span>}
          </dd>
        </div>
        <div>
          <dt>Preferred zone</dt>
          <dd>{guest.preferredZone || <span className="profile__none">No preference</span>}</dd>
        </div>
        {guest.notes && (
          <div>
            <dt>Notes</dt>
            <dd className="profile__para">{guest.notes}</dd>
          </div>
        )}
      </dl>
      <button type="button" className="textbutton profile__edit" onClick={onEdit}>
        Edit details
      </button>

      <section className="profile__section" aria-labelledby={`${uid}-conn`}>
        <div className="profile__section-head">
          <h3 id={`${uid}-conn`} className="profile__section-title">
            Connections <span className="profile__count">{total}</span>
          </h3>
          {!connect && (
            <button
              type="button"
              className="ghostbutton"
              onClick={() => onConnectChange({ kind: 'prefer', mutual: true, targetId: null })}
              disabled={data.guests.length < 2}
            >
              + Connect
            </button>
          )}
        </div>

        <AnimatePresence initial={false}>
          {connect && (
            <motion.div
              key="composer"
              className="connect"
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
            >
              <ChoiceGroup<RelationKind>
                name={`${uid}-kind`}
                legend="1 · How are they connected?"
                options={RELATION_KINDS}
                value={connect.kind}
                onChange={(v) => onConnectChange({ ...connect, kind: v ?? 'prefer' })}
                layout="tiles"
                required
              />
              {connect.kind === 'prefer' && (
                <label className="check">
                  <input
                    type="checkbox"
                    checked={connect.mutual}
                    onChange={(e) => onConnectChange({ ...connect, mutual: e.target.checked })}
                  />
                  <span>Mutual — both would like to sit together</span>
                </label>
              )}
              {(connect.kind === 'household' || connect.kind === 'together') && !rel.household && (
                <div className="connect__household">
                  <label htmlFor={`${uid}-hh`} className="field__label">
                    Name for the new household
                  </label>
                  <input
                    id={`${uid}-hh`}
                    className="connect__input"
                    value={householdName}
                    maxLength={GUEST_LIMITS.householdName}
                    placeholder={suggestHouseholdName(guest.fullName)}
                    onChange={(e) => setHouseholdName(e.target.value)}
                  />
                </div>
              )}
              <GuestPicker
                label="2 · With whom?"
                description="Select a guest in the universe, or choose from this list."
                guests={data.guests.filter((g) => g.id !== guest.id)}
                households={data.households}
                selected={connect.targetId ? [connect.targetId] : []}
                onToggle={(id) => onConnectChange({ ...connect, targetId: connect.targetId === id ? null : id })}
                disabledReason={(id) => relationshipError(data, connect.kind, guest.id, id, { mutual: connect.mutual })}
                maxVisible={40}
              />
              <p className="connect__sentence" aria-live="polite">
                {target
                  ? error ?? sentence(connect.kind, guest.fullName, target.fullName, rel.household?.name ?? null, connect.mutual)
                  : 'Choose the other guest to see the connection.'}
              </p>
              <div className="connect__actions">
                <button type="button" className="textbutton" onClick={() => onConnectChange(null)}>
                  Cancel
                </button>
                <button type="button" className="primebutton" onClick={create} disabled={!target || !!error}>
                  Create connection
                </button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {total === 0 && !connect && (
          <p className="profile__none profile__empty">
            No connections yet. Connect {guest.fullName} to a household, a companion, or someone to keep apart from.
          </p>
        )}

        {rel.household && (
          <div className="rel rel--household">
            <div className="rel__head">
              {renaming !== null ? (
                <form
                  className="rel__rename"
                  onSubmit={(e) => {
                    e.preventDefault()
                    if (!rel.household) return
                    dispatch({ type: 'rename-household', householdId: rel.household.id, name: renaming })
                    setRenaming(null)
                  }}
                >
                  <label className="visually-hidden" htmlFor={`${uid}-rename`}>
                    Household name
                  </label>
                  <input
                    id={`${uid}-rename`}
                    className="connect__input"
                    value={renaming}
                    maxLength={GUEST_LIMITS.householdName}
                    onChange={(e) => setRenaming(e.target.value)}
                  />
                  <button type="submit" className="textbutton">
                    Save
                  </button>
                  <button type="button" className="textbutton" onClick={() => setRenaming(null)}>
                    Cancel
                  </button>
                </form>
              ) : (
                <>
                  <h4 className="rel__title">{rel.household.name}</h4>
                  <button type="button" className="textbutton" onClick={() => setRenaming(rel.household?.name ?? '')}>
                    Rename
                  </button>
                </>
              )}
            </div>
            <label className="switch switch--small">
              <input
                type="checkbox"
                checked={rel.household.seatTogether}
                onChange={(e) => {
                  if (!rel.household) return
                  const conflict = e.target.checked ? seatTogetherConflict(data, rel.household.id) : null
                  setBlocked(conflict)
                  if (conflict) return
                  dispatch({ type: 'set-seat-together', householdId: rel.household.id, value: e.target.checked })
                  onAnnounce(
                    e.target.checked
                      ? `The ${rel.household.name} will always be seated together.`
                      : `The ${rel.household.name} may be seated at different tables.`,
                  )
                }}
              />
              <span className="switch__track" aria-hidden="true" />
              <span className="switch__text">Must sit together</span>
            </label>
            {blocked && (
              <p className="field__error" role="alert">
                {blocked}
              </p>
            )}
            <ul className="rel__list">
              {rel.householdMembers.map((m) => (
                <li key={m.id}>
                  <button type="button" className="rel__guest" onClick={() => onSelect(m.id)}>
                    {m.fullName}
                  </button>
                </li>
              ))}
              {rel.householdMembers.length === 0 && <li className="profile__none">No other members yet.</li>}
            </ul>
            <button
              type="button"
              className="textbutton rel__leave"
              onClick={() => {
                dispatch({ type: 'leave-household', guestId: guest.id })
                onAnnounce(`${guest.fullName} left the ${rel.household?.name}.`)
              }}
            >
              Leave household
            </button>
          </div>
        )}

        {rel.prefers.length > 0 && (
          <div className="rel rel--prefer">
            <h4 className="rel__title">Prefers to sit with</h4>
            <ul className="rel__list">
              {rel.prefers.map((r) => (
                <li key={r.link.id}>
                  <button type="button" className="rel__guest" onClick={() => onSelect(r.guest.id)}>
                    {r.guest.fullName}
                  </button>
                  <span className="rel__tag">{r.mutual ? 'Mutual' : 'One-way'}</span>
                  <button
                    type="button"
                    className="rel__remove"
                    onClick={() => {
                      dispatch({ type: 'remove-companion', id: r.link.id })
                      onAnnounce(`${guest.fullName} no longer prefers to sit with ${r.guest.fullName}.`)
                    }}
                  >
                    <span aria-hidden="true">×</span>
                    <span className="visually-hidden">
                      Remove {guest.fullName}’s wish to sit with {r.guest.fullName}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {rel.wishedBy.length > 0 && (
          <div className="rel rel--prefer">
            <h4 className="rel__title">Would like to sit with {guest.fullName.split(' ')[0]}</h4>
            <ul className="rel__list">
              {rel.wishedBy.map((r) => (
                <li key={r.link.id}>
                  <button type="button" className="rel__guest" onClick={() => onSelect(r.guest.id)}>
                    {r.guest.fullName}
                  </button>
                  <span className="rel__tag">One-way</span>
                  <button
                    type="button"
                    className="rel__remove"
                    onClick={() => {
                      dispatch({ type: 'remove-companion', id: r.link.id })
                      onAnnounce(`${r.guest.fullName} no longer prefers to sit with ${guest.fullName}.`)
                    }}
                  >
                    <span aria-hidden="true">×</span>
                    <span className="visually-hidden">
                      Remove {r.guest.fullName}’s wish to sit with {guest.fullName}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {rel.apart.length > 0 && (
          <div className="rel rel--apart">
            <h4 className="rel__title">Keep apart from</h4>
            <ul className="rel__list">
              {rel.apart.map((r) => (
                <li key={r.link.id}>
                  <button type="button" className="rel__guest" onClick={() => onSelect(r.guest.id)}>
                    {r.guest.fullName}
                  </button>
                  <button
                    type="button"
                    className="rel__remove"
                    onClick={() => {
                      dispatch({ type: 'remove-keep-apart', id: r.link.id })
                      onAnnounce(`${guest.fullName} and ${r.guest.fullName} are no longer kept apart.`)
                    }}
                  >
                    <span aria-hidden="true">×</span>
                    <span className="visually-hidden">
                      Stop keeping {guest.fullName} and {r.guest.fullName} apart
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <footer className="profile__foot">
        {confirmRemove ? (
          <div className="profile__confirm" role="alert">
            <p>
              Remove {guest.fullName}
              {removable > 0 ? ` and ${removable} ${removable === 1 ? 'relationship' : 'relationships'}` : ''}? This cannot be undone.
            </p>
            <div>
              <button type="button" className="textbutton" onClick={() => setConfirmRemove(false)}>
                Keep
              </button>
              <button
                type="button"
                className="dangerbutton"
                onClick={() => {
                  dispatch({ type: 'remove-guest', id: guest.id })
                  onAnnounce(`${guest.fullName} removed.`)
                  onClose()
                }}
              >
                Remove guest
              </button>
            </div>
          </div>
        ) : (
          <button type="button" className="textbutton profile__remove" onClick={() => setConfirmRemove(true)}>
            Remove guest
          </button>
        )}
      </footer>
    </div>
  )
}
