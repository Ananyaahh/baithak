import { useEffect, useId, useRef, useState } from 'react'

import { GuestPortrait } from '../../portraits/GuestPortrait'
import { backdropFor } from '../../portraits/traits'
import { GUEST_LIMITS, RSVP_LABELS, type GuestId, type GuestUniverseData, type HouseholdId } from '../../state/guests/model'
import type { GuestAction } from '../../state/guests/reducer'
import { seatTogetherConflict } from '../../state/guests/rules'

interface HouseholdPanelProps {
  readonly data: GuestUniverseData
  readonly dispatch: (action: GuestAction) => void
  readonly householdId: HouseholdId
  readonly onSelectGuest: (id: GuestId) => void
  readonly onClose: () => void
  readonly onAnnounce: (message: string) => void
}

/** Profile of a selected household: its members, the seat-together rule and its ties to other guests. */
export function HouseholdPanel({ data, dispatch, householdId, onSelectGuest, onClose, onAnnounce }: HouseholdPanelProps) {
  const uid = useId()
  const heading = useRef<HTMLHeadingElement>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [blocked, setBlocked] = useState<string | null>(null)

  useEffect(() => {
    heading.current?.focus({ preventScroll: true })
  }, [])

  const household = data.households.find((h) => h.id === householdId)
  if (!household) return null
  const members = data.guests.filter((g) => g.householdId === household.id)
  const memberIds = new Set(members.map((m) => m.id))
  const name = (id: GuestId) => data.guests.find((g) => g.id === id)?.fullName ?? 'Unknown guest'

  const wishes = data.companions
    .filter((c) => memberIds.has(c.guestId) !== memberIds.has(c.companionId))
    .map((c) => ({ id: c.id, text: `${name(c.guestId)} → ${name(c.companionId)}`, guest: memberIds.has(c.guestId) ? c.companionId : c.guestId }))
  const apart = data.keepApart
    .filter((k) => memberIds.has(k.a) !== memberIds.has(k.b))
    .map((k) => ({ id: k.id, text: `${name(k.a)} · ${name(k.b)}`, guest: memberIds.has(k.a) ? k.b : k.a }))
  const confirmed = members.filter((m) => m.rsvp === 'confirmed').length

  return (
    <div className="profile household-panel" data-media>
      <div className="household-panel__portraits" aria-hidden="true" style={{ ['--hue' as string]: backdropFor(household.id) }}>
        {members.slice(0, 5).map((m) => (
          <span key={m.id} className="household-panel__portrait">
            <GuestPortrait guestId={m.id} backdrop={backdropFor(household.id)} />
          </span>
        ))}
      </div>

      <header className="profile__head">
        <p className="profile__eyebrow">
          Household
          {household.origin === 'demo' && <span className="profile__demo">Demonstration</span>}
        </p>
        {renaming !== null ? (
          <form
            className="rel__rename"
            onSubmit={(e) => {
              e.preventDefault()
              const next = renaming.trim()
              if (!next) return
              dispatch({ type: 'rename-household', householdId: household.id, name: next })
              onAnnounce(`Household renamed to ${next}.`)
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
              autoFocus
            />
            <button type="submit" className="textbutton">
              Save
            </button>
            <button type="button" className="textbutton" onClick={() => setRenaming(null)}>
              Cancel
            </button>
          </form>
        ) : (
          <h2 className="profile__name" ref={heading} tabIndex={-1}>
            {household.name}
          </h2>
        )}
        <button type="button" className="profile__close" onClick={onClose}>
          <span aria-hidden="true">×</span>
          <span className="visually-hidden">Close household</span>
        </button>
      </header>

      <p className="household-panel__summary">
        {members.length} {members.length === 1 ? 'guest' : 'guests'} · {confirmed} confirmed
        {renaming === null && (
          <button type="button" className="textbutton" onClick={() => setRenaming(household.name)}>
            Rename
          </button>
        )}
      </p>

      <label className="switch">
        <input
          type="checkbox"
          checked={household.seatTogether}
          onChange={(e) => {
            const conflict = e.target.checked ? seatTogetherConflict(data, household.id) : null
            setBlocked(conflict)
            if (conflict) return
            dispatch({ type: 'set-seat-together', householdId: household.id, value: e.target.checked })
            onAnnounce(
              e.target.checked
                ? `The ${household.name} will always be seated together.`
                : `The ${household.name} may be seated at different tables.`,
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

      <section className="profile__section" aria-labelledby={`${uid}-members`}>
        <h3 id={`${uid}-members`} className="profile__section-title">
          Members
        </h3>
        <ul className="household-panel__members">
          {members.map((m) => (
            <li key={m.id}>
              <button type="button" className="household-panel__member" onClick={() => onSelectGuest(m.id)}>
                <span className="household-panel__thumb" aria-hidden="true">
                  <GuestPortrait guestId={m.id} backdrop={backdropFor(household.id)} />
                </span>
                <span>
                  <span className="household-panel__member-name">{m.fullName}</span>
                  <span className="household-panel__member-rsvp">{RSVP_LABELS[m.rsvp]}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section className="profile__section" aria-labelledby={`${uid}-ties`}>
        <h3 id={`${uid}-ties`} className="profile__section-title">
          Ties beyond the household <span className="profile__count">{wishes.length + apart.length}</span>
        </h3>
        {wishes.length + apart.length === 0 && <p className="profile__none">No seating wishes or separations with other guests.</p>}
        {wishes.length > 0 && (
          <div className="rel rel--prefer">
            <h4 className="rel__title">Would like to sit together</h4>
            <ul className="rel__list">
              {wishes.map((w) => (
                <li key={w.id}>
                  <button type="button" className="rel__guest" onClick={() => onSelectGuest(w.guest)}>
                    {w.text}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {apart.length > 0 && (
          <div className="rel rel--apart">
            <h4 className="rel__title">Kept apart</h4>
            <ul className="rel__list">
              {apart.map((a) => (
                <li key={a.id}>
                  <button type="button" className="rel__guest" onClick={() => onSelectGuest(a.guest)}>
                    {a.text}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        <p className="household-panel__hint">Select a member to add or remove their connections.</p>
      </section>
    </div>
  )
}
