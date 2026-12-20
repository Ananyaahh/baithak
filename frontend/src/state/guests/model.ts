/**
 * Guest Universe data model (Page 3).
 *
 * Guest data is kept separate from relationship data, and both are separate
 * from presentation (positions, selection, filters), so the same state can
 * later be sent to the backend unchanged in meaning.
 *
 * Backend mapping (backend/app/models, docs/domain-specification.md):
 *  - Guest.fullName                 → Guest.full_name (String 200)
 *  - Guest.rsvp                     → Guest.attendance_status
 *                                     (INVITED | CONFIRMED | DECLINED; the
 *                                     backend also has CANCELLED, not offered here)
 *  - Guest.requiresAccessibleSeating→ Guest.requires_accessible_seating (BR-HC-5)
 *  - Guest.householdId              → HouseholdMember (at most one per guest, D3)
 *  - Household.seatTogether         → Household.grouping_rule REQUIRED | NONE (BR-HC-3)
 *  - Companion (directional)        → GuestPreference COMPANION (BR-SP-2);
 *                                     a mutual wish is two records
 *  - KeepApart (a < b)              → SeatingConstraint KEEP_APART, canonical
 *                                     order guest_id < other_guest_id (BR-HC-4)
 *  - Guest.preferredZone            → GuestPreference PREFERRED_ZONE needs a Zone,
 *                                     which does not exist until the venue is laid
 *                                     out. Kept as a label for now.
 *  - dietary, accessibilityNotes,
 *    notes                          → not in the backend model; frontend only.
 *
 * Nothing here is persisted. It lives in memory for this session.
 */

export type GuestId = string
export type HouseholdId = string

export const RSVP_STATUSES = ['invited', 'confirmed', 'declined'] as const
export type Rsvp = (typeof RSVP_STATUSES)[number]

export const RSVP_LABELS: Record<Rsvp, string> = {
  invited: 'Invited',
  confirmed: 'Confirmed',
  declined: 'Declined',
}

/** Where a record came from. Demonstration records are never real attendees. */
export type Origin = 'demo' | 'manual' | 'csv'

export interface Guest {
  readonly id: GuestId
  readonly fullName: string
  readonly householdId: HouseholdId | null
  readonly rsvp: Rsvp
  readonly dietary: readonly string[]
  readonly requiresAccessibleSeating: boolean
  readonly accessibilityNotes: string
  readonly preferredZone: string
  readonly notes: string
  readonly origin: Origin
}

export interface Household {
  readonly id: HouseholdId
  readonly name: string
  /** Backend grouping rule REQUIRED: all included members share one table. */
  readonly seatTogether: boolean
  readonly origin: Origin
}

/** A directional soft wish: `guestId` would like to sit with `companionId`. */
export interface Companion {
  readonly id: string
  readonly guestId: GuestId
  readonly companionId: GuestId
}

/** A symmetric hard rule, stored in canonical order (`a < b`). */
export interface KeepApart {
  readonly id: string
  readonly a: GuestId
  readonly b: GuestId
}

export interface GuestUniverseData {
  readonly guests: readonly Guest[]
  readonly households: readonly Household[]
  readonly companions: readonly Companion[]
  readonly keepApart: readonly KeepApart[]
}

export const EMPTY_UNIVERSE: GuestUniverseData = {
  guests: [],
  households: [],
  companions: [],
  keepApart: [],
}

/**
 * Field lengths follow the backend where it defines them (names: 200).
 * Guest, preference and constraint counts follow the provisional event limits
 * in the domain specification (BR-LIM-5: 200 / 400 / 400).
 */
export const GUEST_LIMITS = {
  fullName: 200,
  householdName: 200,
  dietaryItem: 60,
  accessibilityNotes: 300,
  preferredZone: 80,
  notes: 1000,
  guests: 200,
  companions: 400,
  keepApart: 400,
} as const

/** Common dietary requirements offered as quick choices; free text is also allowed. */
export const DIETARY_OPTIONS = [
  'Vegetarian',
  'Vegan',
  'Halal',
  'Kosher',
  'Gluten-free',
  'Dairy-free',
  'Nut allergy',
  'Shellfish allergy',
] as const

/** Trim and collapse internal whitespace. */
export function cleanText(value: string): string {
  return value.replace(/\s+/g, ' ').trim()
}

/** Comparison key for names: whitespace-collapsed, case- and accent-insensitive. */
export function nameKey(value: string): string {
  return cleanText(value)
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLocaleLowerCase()
}

let counter = 0

/** Local identifier. UUIDs when available (secure contexts), otherwise a fallback. */
export function newId(prefix: string): string {
  const c = globalThis.crypto
  if (c && typeof c.randomUUID === 'function') return `${prefix}-${c.randomUUID()}`
  counter += 1
  return `${prefix}-${Date.now().toString(36)}-${counter.toString(36)}-${Math.random().toString(36).slice(2, 8)}`
}

/** Canonical (sorted) order for a symmetric pair. */
export function canonicalPair(x: GuestId, y: GuestId): [GuestId, GuestId] {
  return x < y ? [x, y] : [y, x]
}
