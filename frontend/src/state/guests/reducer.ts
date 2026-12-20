import {
  GUEST_LIMITS,
  canonicalPair,
  cleanText,
  newId,
  type Companion,
  type Guest,
  type GuestId,
  type GuestUniverseData,
  type Household,
  type HouseholdId,
  type KeepApart,
  type Origin,
  type Rsvp,
} from './model'
import {
  findDuplicate,
  findHouseholdByName,
  hasCompanion,
  hasKeepApart,
  householdJoinConflict,
  relationshipError,
  seatTogetherConflict,
  suggestHouseholdName,
  type GuestInput,
  type RelationKind,
} from './rules'

/** A guest to be created, with an id chosen by the caller so relations can refer to it. */
export interface NewGuest extends GuestInput {
  readonly id: GuestId
}

export type GuestAction =
  | {
      readonly type: 'add-guests'
      readonly guests: readonly NewGuest[]
      /** Directional wishes: [guest, companion]. */
      readonly companions?: readonly (readonly [GuestId, GuestId])[]
      readonly keepApart?: readonly (readonly [GuestId, GuestId])[]
      readonly origin: Origin
    }
  | { readonly type: 'update-guest'; readonly id: GuestId; readonly input: GuestInput }
  | { readonly type: 'set-rsvp'; readonly id: GuestId; readonly rsvp: Rsvp }
  | { readonly type: 'remove-guest'; readonly id: GuestId }
  | {
      readonly type: 'add-relation'
      readonly kind: RelationKind
      readonly sourceId: GuestId
      readonly targetId: GuestId
      readonly mutual?: boolean
      /** Name for a new household when the source has none. */
      readonly householdName?: string
    }
  | { readonly type: 'remove-companion'; readonly id: string }
  | { readonly type: 'remove-keep-apart'; readonly id: string }
  | { readonly type: 'leave-household'; readonly guestId: GuestId }
  | { readonly type: 'set-seat-together'; readonly householdId: HouseholdId; readonly value: boolean }
  | { readonly type: 'rename-household'; readonly householdId: HouseholdId; readonly name: string }
  | { readonly type: 'load'; readonly data: GuestUniverseData }
  | { readonly type: 'remove-origin'; readonly origin: Origin }

/* -------------------------------------------------------------------------
 * Helpers (pure)
 * ---------------------------------------------------------------------- */

/** Drop households that no longer have members. */
function pruneHouseholds(data: GuestUniverseData): GuestUniverseData {
  const used = new Set(data.guests.map((g) => g.householdId).filter(Boolean))
  if (data.households.every((h) => used.has(h.id))) return data
  return { ...data, households: data.households.filter((h) => used.has(h.id)) }
}

/** Find a household by name, or create it. Returns the updated data and its id. */
function ensureHousehold(
  data: GuestUniverseData,
  name: string,
  origin: Origin,
): [GuestUniverseData, HouseholdId | null] {
  const clean = cleanText(name).slice(0, GUEST_LIMITS.householdName)
  if (!clean) return [data, null]
  const existing = findHouseholdByName(data, clean)
  if (existing) return [data, existing.id]
  const household: Household = { id: newId('household'), name: clean, seatTogether: false, origin }
  return [{ ...data, households: [...data.households, household] }, household.id]
}

function guestFromInput(
  id: GuestId,
  input: GuestInput,
  householdId: HouseholdId | null,
  origin: Origin,
): Guest {
  const dietary = [...new Set(input.dietary.map(cleanText).filter(Boolean))]
  return {
    id,
    fullName: cleanText(input.fullName),
    householdId,
    rsvp: input.rsvp,
    dietary,
    requiresAccessibleSeating: input.requiresAccessibleSeating,
    accessibilityNotes: input.accessibilityNotes.trim(),
    preferredZone: cleanText(input.preferredZone),
    notes: input.notes.trim(),
    origin,
  }
}

function patchGuest(data: GuestUniverseData, id: GuestId, patch: Partial<Guest>): GuestUniverseData {
  return { ...data, guests: data.guests.map((g) => (g.id === id ? { ...g, ...patch } : g)) }
}

function addCompanion(data: GuestUniverseData, from: GuestId, to: GuestId): GuestUniverseData {
  if (from === to || hasCompanion(data, from, to) || hasKeepApart(data, from, to)) return data
  if (data.companions.length >= GUEST_LIMITS.companions) return data
  const c: Companion = { id: newId('pref'), guestId: from, companionId: to }
  return { ...data, companions: [...data.companions, c] }
}

function addKeepApart(data: GuestUniverseData, x: GuestId, y: GuestId): GuestUniverseData {
  if (relationshipError(data, 'apart', x, y)) return data
  const [a, b] = canonicalPair(x, y)
  const k: KeepApart = { id: newId('apart'), a, b }
  return { ...data, keepApart: [...data.keepApart, k] }
}

/* -------------------------------------------------------------------------
 * Reducer
 * ---------------------------------------------------------------------- */

export function guestUniverseReducer(
  state: GuestUniverseData,
  action: GuestAction,
): GuestUniverseData {
  switch (action.type) {
    case 'add-guests': {
      let data = state
      for (const input of action.guests) {
        if (data.guests.length >= GUEST_LIMITS.guests) break
        if (data.guests.some((g) => g.id === input.id)) continue
        // Callers validate first; this is a final guard against duplicate names.
        if (!cleanText(input.fullName) || findDuplicate(data, input.fullName)) continue
        let householdId: HouseholdId | null
        ;[data, householdId] = ensureHousehold(data, input.householdName, action.origin)
        if (householdId) {
          const household = data.households.find((h) => h.id === householdId) ?? null
          // A new guest has no rules yet, so a join can only conflict through
          // rules added below; those are then skipped by addKeepApart.
          if (householdJoinConflict(data, input.id, household)) householdId = null
        }
        data = {
          ...data,
          guests: [...data.guests, guestFromInput(input.id, input, householdId, action.origin)],
        }
      }
      const exists = (id: GuestId) => data.guests.some((g) => g.id === id)
      for (const [from, to] of action.companions ?? [])
        if (exists(from) && exists(to)) data = addCompanion(data, from, to)
      for (const [x, y] of action.keepApart ?? [])
        if (exists(x) && exists(y)) data = addKeepApart(data, x, y)
      return pruneHouseholds(data)
    }

    case 'update-guest': {
      const guest = state.guests.find((g) => g.id === action.id)
      if (!guest || !cleanText(action.input.fullName)) return state
      if (findDuplicate(state, action.input.fullName, guest.id)) return state
      let [data, householdId] = ensureHousehold(state, action.input.householdName, 'manual')
      const household = data.households.find((h) => h.id === householdId) ?? null
      if (householdJoinConflict(data, guest.id, household)) return state
      data = {
        ...data,
        guests: data.guests.map((g) =>
          g.id === guest.id ? guestFromInput(g.id, action.input, householdId, g.origin) : g,
        ),
      }
      return pruneHouseholds(data)
    }

    case 'set-rsvp':
      return patchGuest(state, action.id, { rsvp: action.rsvp })

    case 'remove-guest': {
      if (!state.guests.some((g) => g.id === action.id)) return state
      return pruneHouseholds({
        guests: state.guests.filter((g) => g.id !== action.id),
        households: state.households,
        companions: state.companions.filter(
          (c) => c.guestId !== action.id && c.companionId !== action.id,
        ),
        keepApart: state.keepApart.filter((k) => k.a !== action.id && k.b !== action.id),
      })
    }

    case 'add-relation': {
      const { kind, sourceId, targetId, mutual } = action
      if (relationshipError(state, kind, sourceId, targetId, { mutual })) return state
      switch (kind) {
        case 'prefer': {
          let data = addCompanion(state, sourceId, targetId)
          if (mutual) data = addCompanion(data, targetId, sourceId)
          return data
        }
        case 'apart':
          return addKeepApart(state, sourceId, targetId)
        case 'household':
        case 'together': {
          const source = state.guests.find((g) => g.id === sourceId)
          if (!source) return state
          let data = state
          let householdId = source.householdId
          if (!householdId) {
            const household: Household = {
              id: newId('household'),
              name:
                cleanText(action.householdName ?? '').slice(0, GUEST_LIMITS.householdName) ||
                suggestHouseholdName(source.fullName),
              seatTogether: false,
              origin: 'manual',
            }
            householdId = household.id
            data = patchGuest(
              { ...data, households: [...data.households, household] },
              sourceId,
              { householdId },
            )
          }
          data = patchGuest(data, targetId, { householdId })
          if (kind === 'together') {
            const id = householdId
            data = {
              ...data,
              households: data.households.map((h) => (h.id === id ? { ...h, seatTogether: true } : h)),
            }
          }
          return pruneHouseholds(data)
        }
      }
      return state
    }

    case 'remove-companion':
      return { ...state, companions: state.companions.filter((c) => c.id !== action.id) }

    case 'remove-keep-apart':
      return { ...state, keepApart: state.keepApart.filter((k) => k.id !== action.id) }

    case 'leave-household':
      return pruneHouseholds(patchGuest(state, action.guestId, { householdId: null }))

    case 'set-seat-together': {
      if (action.value && seatTogetherConflict(state, action.householdId)) return state
      return {
        ...state,
        households: state.households.map((h) =>
          h.id === action.householdId ? { ...h, seatTogether: action.value } : h,
        ),
      }
    }

    case 'rename-household': {
      const name = cleanText(action.name).slice(0, GUEST_LIMITS.householdName)
      const clash = findHouseholdByName(state, name)
      if (!name || (clash && clash.id !== action.householdId)) return state
      return {
        ...state,
        households: state.households.map((h) => (h.id === action.householdId ? { ...h, name } : h)),
      }
    }

    case 'load':
      return action.data

    case 'remove-origin': {
      const removed = new Set(state.guests.filter((g) => g.origin === action.origin).map((g) => g.id))
      return pruneHouseholds({
        guests: state.guests.filter((g) => !removed.has(g.id)),
        households: state.households,
        companions: state.companions.filter((c) => !removed.has(c.guestId) && !removed.has(c.companionId)),
        keepApart: state.keepApart.filter((k) => !removed.has(k.a) && !removed.has(k.b)),
      })
    }
  }
}

/* -------------------------------------------------------------------------
 * Selectors
 * ---------------------------------------------------------------------- */

export interface UniverseCounts {
  readonly guests: number
  readonly confirmed: number
  readonly invited: number
  readonly declined: number
  readonly households: number
  /** Directional companion wishes (a mutual pair counts twice, as in the backend). */
  readonly preferences: number
  readonly mutualPairs: number
  readonly keepApart: number
  readonly seatTogether: number
}

export function universeCounts(data: GuestUniverseData): UniverseCounts {
  let mutual = 0
  for (const c of data.companions)
    if (c.guestId < c.companionId && hasCompanion(data, c.companionId, c.guestId)) mutual += 1
  return {
    guests: data.guests.length,
    confirmed: data.guests.filter((g) => g.rsvp === 'confirmed').length,
    invited: data.guests.filter((g) => g.rsvp === 'invited').length,
    declined: data.guests.filter((g) => g.rsvp === 'declined').length,
    households: data.households.length,
    preferences: data.companions.length,
    mutualPairs: mutual,
    keepApart: data.keepApart.length,
    seatTogether: data.households.filter((h) => h.seatTogether).length,
  }
}

export interface GuestRelations {
  readonly household: Household | null
  readonly householdMembers: readonly Guest[]
  /** Wishes this guest holds, with whether the other guest wishes it back. */
  readonly prefers: readonly { readonly link: Companion; readonly guest: Guest; readonly mutual: boolean }[]
  /** One-way wishes other guests hold for this guest. */
  readonly wishedBy: readonly { readonly link: Companion; readonly guest: Guest }[]
  readonly apart: readonly { readonly link: KeepApart; readonly guest: Guest }[]
}

export function relationsOf(data: GuestUniverseData, id: GuestId): GuestRelations {
  const byId = new Map(data.guests.map((g) => [g.id, g]))
  const guest = byId.get(id)
  const household = data.households.find((h) => h.id === guest?.householdId) ?? null
  const prefers = data.companions
    .filter((c) => c.guestId === id && byId.has(c.companionId))
    .map((link) => ({
      link,
      guest: byId.get(link.companionId) as Guest,
      mutual: hasCompanion(data, link.companionId, id),
    }))
  const wishedBy = data.companions
    .filter((c) => c.companionId === id && byId.has(c.guestId) && !hasCompanion(data, id, c.guestId))
    .map((link) => ({ link, guest: byId.get(link.guestId) as Guest }))
  const apart = data.keepApart
    .filter((k) => k.a === id || k.b === id)
    .map((link) => ({ link, guest: byId.get(link.a === id ? link.b : link.a) }))
    .filter((r): r is { link: KeepApart; guest: Guest } => r.guest !== undefined)
  return {
    household,
    householdMembers: household ? data.guests.filter((g) => g.householdId === household.id && g.id !== id) : [],
    prefers,
    wishedBy,
    apart,
  }
}
