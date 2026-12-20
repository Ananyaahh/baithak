import type { GuestUniverseData } from '../guests/model'
import { totalSeats, type VenueLayout } from '../venue/model'
import { includedGuests } from './model'

export interface Readiness {
  readonly included: number
  readonly confirmed: number
  readonly invited: number
  readonly declined: number
  readonly tables: number
  readonly seats: number
  readonly accessibleTables: number
  readonly accessibleGuests: number
  readonly requiredHouseholds: number
  readonly keepApart: number
  readonly companionPairs: number
  readonly zonePrefs: number
  readonly unknownZonePrefs: number
  /** Problems that make a valid arrangement impossible. */
  readonly blockers: readonly string[]
  /** Information worth knowing before optimizing. */
  readonly notes: readonly string[]
}

export function readiness(data: GuestUniverseData, layout: VenueLayout, includeInvited: boolean): Readiness {
  const included = includedGuests(data, includeInvited)
  const ids = new Set(included.map((g) => g.id))
  const seats = totalSeats(layout)
  const accessibleTables = layout.tables.filter((t) => t.accessible)
  const accessibleGuests = included.filter((g) => g.requiresAccessibleSeating)
  const zoneNames = new Set(layout.zones.map((z) => z.name.trim().toLowerCase()))
  const withZone = included.filter((g) => g.preferredZone.trim())
  const unknownZone = withZone.filter((g) => !zoneNames.has(g.preferredZone.trim().toLowerCase()))
  const pairs = new Set<string>()
  for (const c of data.companions)
    if (ids.has(c.guestId) && ids.has(c.companionId)) pairs.add([c.guestId, c.companionId].sort().join('|'))
  const required = data.households.filter((h) => h.seatTogether)
  const largestTable = layout.tables.reduce((m, t) => Math.max(m, t.seats), 0)

  const blockers: string[] = []
  const notes: string[] = []
  if (included.length === 0)
    blockers.push(
      includeInvited
        ? 'No guests are included yet. Add guests on the Guests page.'
        : 'No guest has confirmed yet. Include guests who have not replied, or update RSVPs.',
    )
  if (layout.tables.length === 0) blockers.push('There are no tables. Add tables on the Venue page.')
  else if (seats < included.length)
    blockers.push(`${included.length} guests are included but the tables seat only ${seats}. Add ${included.length - seats} seats.`)
  if (accessibleGuests.length > 0) {
    const accSeats = accessibleTables.reduce((n, t) => n + t.seats, 0)
    if (accessibleTables.length === 0)
      blockers.push(`${accessibleGuests.length} guests need accessible seating, but no table is marked accessible.`)
    else if (accSeats < accessibleGuests.length)
      blockers.push(`${accessibleGuests.length} guests need accessible seating; accessible tables seat only ${accSeats}.`)
  }
  for (const h of required) {
    const n = included.filter((g) => g.householdId === h.id).length
    if (n > largestTable && layout.tables.length > 0)
      blockers.push(`The ${h.name} (${n} guests, must sit together) is larger than the largest table (${largestTable}).`)
  }
  if (unknownZone.length > 0)
    notes.push(
      `${unknownZone.length} preferred ${unknownZone.length === 1 ? 'zone does' : 'zones do'} not match a venue zone and cannot be honoured.`,
    )
  const declined = data.guests.filter((g) => g.rsvp === 'declined').length
  if (declined > 0) notes.push(`${declined} declined ${declined === 1 ? 'guest is' : 'guests are'} never seated.`)
  if (!includeInvited) {
    const inv = data.guests.filter((g) => g.rsvp === 'invited').length
    if (inv > 0) notes.push(`${inv} ${inv === 1 ? 'guest has' : 'guests have'} not replied and ${inv === 1 ? 'is' : 'are'} not included.`)
  }

  return {
    included: included.length,
    confirmed: data.guests.filter((g) => g.rsvp === 'confirmed').length,
    invited: data.guests.filter((g) => g.rsvp === 'invited').length,
    declined,
    tables: layout.tables.length,
    seats,
    accessibleTables: accessibleTables.length,
    accessibleGuests: accessibleGuests.length,
    requiredHouseholds: required.length,
    keepApart: data.keepApart.filter((k) => ids.has(k.a) && ids.has(k.b)).length,
    companionPairs: pairs.size,
    zonePrefs: withZone.length - unknownZone.length,
    unknownZonePrefs: unknownZone.length,
    blockers,
    notes,
  }
}
