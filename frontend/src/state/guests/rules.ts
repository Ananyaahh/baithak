import {
  GUEST_LIMITS,
  RSVP_STATUSES,
  canonicalPair,
  cleanText,
  nameKey,
  type Guest,
  type GuestId,
  type GuestUniverseData,
  type Household,
  type HouseholdId,
  type Rsvp,
} from './model'

/* -------------------------------------------------------------------------
 * Guest input and validation
 * ---------------------------------------------------------------------- */

/** What the creation and editing interfaces collect for one guest. */
export interface GuestInput {
  readonly fullName: string
  /** Household by name; matched case-insensitively or created. Empty = none. */
  readonly householdName: string
  readonly rsvp: Rsvp
  readonly dietary: readonly string[]
  readonly requiresAccessibleSeating: boolean
  readonly accessibilityNotes: string
  readonly preferredZone: string
  readonly notes: string
}

export const EMPTY_GUEST_INPUT: GuestInput = {
  fullName: '',
  householdName: '',
  rsvp: 'invited',
  dietary: [],
  requiresAccessibleSeating: false,
  accessibilityNotes: '',
  preferredZone: '',
  notes: '',
}

export type GuestInputErrors = Partial<Record<keyof GuestInput, string>>

export function isRsvp(value: string): value is Rsvp {
  return (RSVP_STATUSES as readonly string[]).includes(value)
}

export function guestToInput(guest: Guest, households: readonly Household[]): GuestInput {
  return {
    fullName: guest.fullName,
    householdName: households.find((h) => h.id === guest.householdId)?.name ?? '',
    rsvp: guest.rsvp,
    dietary: guest.dietary,
    requiresAccessibleSeating: guest.requiresAccessibleSeating,
    accessibilityNotes: guest.accessibilityNotes,
    preferredZone: guest.preferredZone,
    notes: guest.notes,
  }
}

/** The existing guest with the same name (ignoring case, accents and spacing). */
export function findDuplicate(
  data: GuestUniverseData,
  fullName: string,
  exceptId?: GuestId,
): Guest | null {
  const key = nameKey(fullName)
  if (!key) return null
  return data.guests.find((g) => g.id !== exceptId && nameKey(g.fullName) === key) ?? null
}

export function findHouseholdByName(
  data: GuestUniverseData,
  name: string,
): Household | null {
  const key = nameKey(name)
  if (!key) return null
  return data.households.find((h) => nameKey(h.name) === key) ?? null
}

/** Field-level validation for one guest. `exceptId` is the guest being edited. */
export function validateGuestInput(
  data: GuestUniverseData,
  input: GuestInput,
  exceptId?: GuestId,
): GuestInputErrors {
  const errors: GuestInputErrors = {}
  const name = cleanText(input.fullName)
  if (!name) errors.fullName = 'Enter the guest’s full name.'
  else if (name.length > GUEST_LIMITS.fullName)
    errors.fullName = `Keep the name under ${GUEST_LIMITS.fullName} characters.`
  else {
    const dup = findDuplicate(data, name, exceptId)
    if (dup) errors.fullName = `${dup.fullName} is already on the guest list.`
  }

  const household = cleanText(input.householdName)
  if (household.length > GUEST_LIMITS.householdName)
    errors.householdName = `Keep the household name under ${GUEST_LIMITS.householdName} characters.`
  else if (household && exceptId) {
    const conflict = householdJoinConflict(data, exceptId, findHouseholdByName(data, household))
    if (conflict) errors.householdName = conflict
  }

  if (!isRsvp(input.rsvp)) errors.rsvp = 'Choose an RSVP status.'
  if (input.dietary.some((d) => d.length > GUEST_LIMITS.dietaryItem))
    errors.dietary = `Keep each dietary requirement under ${GUEST_LIMITS.dietaryItem} characters.`
  if (input.accessibilityNotes.length > GUEST_LIMITS.accessibilityNotes)
    errors.accessibilityNotes = `Keep this under ${GUEST_LIMITS.accessibilityNotes} characters.`
  if (input.preferredZone.length > GUEST_LIMITS.preferredZone)
    errors.preferredZone = `Keep the zone under ${GUEST_LIMITS.preferredZone} characters.`
  if (input.notes.length > GUEST_LIMITS.notes)
    errors.notes = `Keep notes under ${GUEST_LIMITS.notes} characters.`
  return errors
}

export function remainingGuestCapacity(data: GuestUniverseData): number {
  return Math.max(0, GUEST_LIMITS.guests - data.guests.length)
}

/* -------------------------------------------------------------------------
 * Relationships
 * ---------------------------------------------------------------------- */

/**
 * Relationship types offered to the organizer. They map onto backend concepts:
 *  - prefer    → COMPANION preference (soft, directional)
 *  - apart     → KEEP_APART constraint (hard, symmetric)
 *  - household → household membership (grouping rule unchanged)
 *  - together  → household membership + grouping rule REQUIRED. The backend has
 *                no pairwise "must sit together"; it is a household rule.
 */
export type RelationKind = 'prefer' | 'apart' | 'household' | 'together'

export const RELATION_KINDS: readonly {
  readonly value: RelationKind
  readonly label: string
  readonly hint: string
}[] = [
  {
    value: 'prefer',
    label: 'Prefers to sit with',
    hint: 'A wish, honoured when the plan allows. One-way unless you make it mutual.',
  },
  {
    value: 'apart',
    label: 'Keep apart',
    hint: 'A firm rule: these two never share a table.',
  },
  {
    value: 'household',
    label: 'Same household',
    hint: 'Groups them as one party. A guest belongs to one household.',
  },
  {
    value: 'together',
    label: 'Must sit together',
    hint: 'A firm rule, kept as a household that is always seated at one table.',
  },
]

export function hasCompanion(data: GuestUniverseData, from: GuestId, to: GuestId): boolean {
  return data.companions.some((c) => c.guestId === from && c.companionId === to)
}

export function hasKeepApart(data: GuestUniverseData, x: GuestId, y: GuestId): boolean {
  const [a, b] = canonicalPair(x, y)
  return data.keepApart.some((k) => k.a === a && k.b === b)
}

export function membersOf(data: GuestUniverseData, householdId: HouseholdId | null): Guest[] {
  if (!householdId) return []
  return data.guests.filter((g) => g.householdId === householdId)
}

function nameOf(data: GuestUniverseData, id: GuestId): string {
  return data.guests.find((g) => g.id === id)?.fullName ?? 'This guest'
}

/** A guest kept apart from someone in a household that must sit together cannot join it. */
export function householdJoinConflict(
  data: GuestUniverseData,
  guestId: GuestId,
  household: Household | null,
): string | null {
  if (!household?.seatTogether) return null
  const clash = membersOf(data, household.id).find(
    (m) => m.id !== guestId && hasKeepApart(data, guestId, m.id),
  )
  if (!clash) return null
  return `${nameOf(data, guestId)} is kept apart from ${clash.fullName}, and the ${household.name} household must sit together.`
}

/** Turning on "seat together" is blocked while two members are kept apart. */
export function seatTogetherConflict(
  data: GuestUniverseData,
  householdId: HouseholdId,
): string | null {
  const members = membersOf(data, householdId)
  for (const m of members) {
    for (const n of members) {
      if (m.id < n.id && hasKeepApart(data, m.id, n.id))
        return `${m.fullName} and ${n.fullName} are kept apart, so this household cannot be seated together. Remove that rule first.`
    }
  }
  return null
}

export interface RelationOptions {
  /** For `prefer`: also add the reverse wish. */
  readonly mutual?: boolean
}

/**
 * Why a relationship cannot be created, or null when it can.
 * Prevents self-relationships, duplicates, contradictions with existing
 * firm rules, and exceeding the provisional event limits.
 */
export function relationshipError(
  data: GuestUniverseData,
  kind: RelationKind,
  sourceId: GuestId,
  targetId: GuestId,
  options: RelationOptions = {},
): string | null {
  if (sourceId === targetId) return 'A guest cannot be connected to themselves.'
  const source = data.guests.find((g) => g.id === sourceId)
  const target = data.guests.find((g) => g.id === targetId)
  if (!source || !target) return 'Choose two guests from the list.'
  const s = source.fullName
  const t = target.fullName
  const sameHousehold = source.householdId !== null && source.householdId === target.householdId
  const sourceHousehold = data.households.find((h) => h.id === source.householdId) ?? null

  switch (kind) {
    case 'prefer': {
      const forward = hasCompanion(data, sourceId, targetId)
      const reverse = hasCompanion(data, targetId, sourceId)
      if (forward && (!options.mutual || reverse))
        return options.mutual
          ? `${s} and ${t} already prefer to sit together.`
          : `${s} already prefers to sit with ${t}.`
      if (hasKeepApart(data, sourceId, targetId))
        return `${s} and ${t} are kept apart. Remove that rule first.`
      const adding = (forward ? 0 : 1) + (options.mutual && !reverse ? 1 : 0)
      if (data.companions.length + adding > GUEST_LIMITS.companions)
        return `An event can hold up to ${GUEST_LIMITS.companions} seating preferences.`
      return null
    }
    case 'apart': {
      if (hasKeepApart(data, sourceId, targetId)) return `${s} and ${t} are already kept apart.`
      if (sameHousehold && sourceHousehold?.seatTogether)
        return `${s} and ${t} are in the ${sourceHousehold.name} household, which must sit together.`
      if (hasCompanion(data, sourceId, targetId) || hasCompanion(data, targetId, sourceId))
        return `There is a wish for ${s} and ${t} to sit together. Remove it first.`
      if (data.keepApart.length + 1 > GUEST_LIMITS.keepApart)
        return `An event can hold up to ${GUEST_LIMITS.keepApart} keep-apart rules.`
      return null
    }
    case 'household': {
      if (sameHousehold) return `${s} and ${t} are already in the same household.`
      return householdJoinConflict(data, targetId, sourceHousehold)
    }
    case 'together': {
      if (sameHousehold && sourceHousehold?.seatTogether)
        return `${s} and ${t} already sit together in the ${sourceHousehold.name} household.`
      if (hasKeepApart(data, sourceId, targetId))
        return `${s} and ${t} are kept apart. Remove that rule first.`
      const group = [
        ...membersOf(data, source.householdId).filter((m) => m.id !== targetId),
        target,
      ]
      if (!group.some((m) => m.id === sourceId)) group.push(source)
      for (const m of group)
        for (const n of group)
          if (m.id < n.id && hasKeepApart(data, m.id, n.id))
            return `${m.fullName} and ${n.fullName} are kept apart, so they cannot share a household that must sit together.`
      return null
    }
  }
}

/** A sensible default name for a new household started from a guest. */
export function suggestHouseholdName(fullName: string): string {
  const parts = cleanText(fullName).split(' ')
  const family = parts.length > 1 ? parts[parts.length - 1] : parts[0]
  return family ? `${family} household` : 'New household'
}
