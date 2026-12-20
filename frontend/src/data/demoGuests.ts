import type {
  Companion,
  Guest,
  GuestUniverseData,
  Household,
  KeepApart,
  Rsvp,
} from '../state/guests/model'
import { canonicalPair } from '../state/guests/model'

/**
 * DEMONSTRATION DATA — illustrative only.
 *
 * These names are invented for showing how the Guest Universe works. They are
 * not real attendees, and every record carries `origin: 'demo'` so the
 * interface can label them and remove them in one action.
 */

interface DemoHousehold {
  readonly key: string
  readonly name: string
  readonly seatTogether: boolean
}

interface DemoGuest {
  readonly key: string
  readonly name: string
  readonly household?: string
  readonly rsvp: Rsvp
  readonly dietary?: readonly string[]
  readonly accessible?: boolean
  readonly accessNotes?: string
  readonly zone?: string
  readonly notes?: string
}

const HOUSEHOLDS: readonly DemoHousehold[] = [
  { key: 'mehta', name: 'Mehta family', seatTogether: true },
  { key: 'okafor', name: 'Okafor household', seatTogether: false },
  { key: 'lindqvist', name: 'Lindqvist household', seatTogether: false },
  { key: 'moreau', name: 'Moreau family', seatTogether: true },
  { key: 'tanaka', name: 'Tanaka household', seatTogether: false },
  { key: 'haddad', name: 'Haddad household', seatTogether: false },
]

const GUESTS: readonly DemoGuest[] = [
  { key: 'anika', name: 'Anika Mehta', household: 'mehta', rsvp: 'confirmed', dietary: ['Vegetarian'], zone: 'Near the stage' },
  { key: 'rohan', name: 'Rohan Mehta', household: 'mehta', rsvp: 'confirmed', dietary: ['Vegetarian'] },
  {
    key: 'kamala',
    name: 'Kamala Mehta',
    household: 'mehta',
    rsvp: 'confirmed',
    dietary: ['Vegetarian'],
    accessible: true,
    accessNotes: 'Uses a wheelchair; step-free route needed.',
    zone: 'Quiet corner',
  },
  { key: 'chidi', name: 'Chidi Okafor', household: 'okafor', rsvp: 'confirmed' },
  { key: 'adaeze', name: 'Adaeze Okafor', household: 'okafor', rsvp: 'invited', dietary: ['Shellfish allergy'] },
  { key: 'elsa', name: 'Elsa Lindqvist', household: 'lindqvist', rsvp: 'confirmed', dietary: ['Gluten-free'] },
  { key: 'johan', name: 'Johan Lindqvist', household: 'lindqvist', rsvp: 'confirmed' },
  { key: 'camille', name: 'Camille Moreau', household: 'moreau', rsvp: 'confirmed', zone: 'Garden terrace' },
  { key: 'theo', name: 'Théo Moreau', household: 'moreau', rsvp: 'confirmed', dietary: ['Nut allergy'] },
  { key: 'ines', name: 'Inès Moreau', household: 'moreau', rsvp: 'confirmed', notes: 'Age 7 — booster seat.' },
  { key: 'hiro', name: 'Hiro Tanaka', household: 'tanaka', rsvp: 'invited' },
  { key: 'yui', name: 'Yui Tanaka', household: 'tanaka', rsvp: 'invited', dietary: ['Dairy-free'] },
  { key: 'omar', name: 'Omar Haddad', household: 'haddad', rsvp: 'confirmed', dietary: ['Halal'] },
  { key: 'lina', name: 'Lina Haddad', household: 'haddad', rsvp: 'declined', dietary: ['Halal'] },
  { key: 'priya', name: 'Priya Raman', rsvp: 'confirmed', dietary: ['Vegan'], zone: 'Near the stage' },
  {
    key: 'marcus',
    name: 'Marcus Bell',
    rsvp: 'confirmed',
    accessNotes: 'Prefers a seat with easy aisle access.',
  },
  { key: 'sofia', name: 'Sofia Alvarez', rsvp: 'confirmed', zone: 'Garden terrace' },
  { key: 'daniel', name: 'Daniel Kowalski', rsvp: 'invited' },
  { key: 'grace', name: 'Grace Liu', rsvp: 'confirmed', dietary: ['Kosher'] },
  { key: 'arjun', name: 'Arjun Nair', rsvp: 'confirmed', notes: 'Giving the second toast.' },
  { key: 'nora', name: 'Nora Fitzgerald', rsvp: 'declined' },
  { key: 'samuel', name: 'Samuel Adeyemi', rsvp: 'invited', dietary: ['Vegetarian'] },
]

/** Directional wishes: [guest, companion]. Mutual pairs appear twice. */
const COMPANIONS: readonly (readonly [string, string])[] = [
  ['priya', 'anika'],
  ['anika', 'priya'],
  ['sofia', 'grace'],
  ['grace', 'sofia'],
  ['arjun', 'priya'],
  ['marcus', 'daniel'],
  ['samuel', 'chidi'],
  ['chidi', 'samuel'],
  ['nora', 'camille'],
  ['hiro', 'johan'],
  ['elsa', 'sofia'],
]

const KEEP_APART: readonly (readonly [string, string])[] = [
  ['daniel', 'nora'],
  ['omar', 'marcus'],
  ['theo', 'arjun'],
]

const gid = (key: string) => `demo-guest-${key}`
const hid = (key: string) => `demo-household-${key}`

export function demoGuestUniverse(): GuestUniverseData {
  const households: Household[] = HOUSEHOLDS.map((h) => ({
    id: hid(h.key),
    name: h.name,
    seatTogether: h.seatTogether,
    origin: 'demo',
  }))
  const guests: Guest[] = GUESTS.map((g) => ({
    id: gid(g.key),
    fullName: g.name,
    householdId: g.household ? hid(g.household) : null,
    rsvp: g.rsvp,
    dietary: g.dietary ?? [],
    requiresAccessibleSeating: g.accessible ?? false,
    accessibilityNotes: g.accessNotes ?? '',
    preferredZone: g.zone ?? '',
    notes: g.notes ?? '',
    origin: 'demo',
  }))
  const companions: Companion[] = COMPANIONS.map(([from, to]) => ({
    id: `demo-pref-${from}-${to}`,
    guestId: gid(from),
    companionId: gid(to),
  }))
  const keepApart: KeepApart[] = KEEP_APART.map(([x, y]) => {
    const [a, b] = canonicalPair(gid(x), gid(y))
    return { id: `demo-apart-${x}-${y}`, a, b }
  })
  return { guests, households, companions, keepApart }
}
