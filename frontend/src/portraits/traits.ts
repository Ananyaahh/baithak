import type { GuestId } from '../state/guests/model'

/**
 * Portrait presentation for guests. This is presentation data only: it is
 * kept outside the guest domain model and never sent anywhere.
 *
 * Every guest is drawn as an ILLUSTRATED portrait (local SVG, no external
 * images). Illustrations are not likenesses of real people. To use real
 * photographs later, register an image per guest in `PORTRAIT_SOURCES`
 * (for example, from an upload); `GuestPortrait` will then render the image
 * instead of the illustration, with the same framing.
 */

export const PORTRAIT_SOURCES: Readonly<Record<GuestId, string>> = {}

export type HairStyle =
  | 'short'
  | 'side-part'
  | 'curly'
  | 'close'
  | 'long'
  | 'wavy'
  | 'bob'
  | 'bun'
  | 'ponytail'
  | 'headscarf'

export type Attire = 'suit-tie' | 'suit-bow' | 'kurta' | 'blazer' | 'shirt' | 'dress-v' | 'dress-boat' | 'saree'

export interface PortraitTraits {
  readonly skin: number
  readonly hair: HairStyle
  readonly hairColor: number
  readonly attire: Attire
  readonly attireColor: number
  readonly accent: number
  readonly beard?: boolean
  readonly glasses?: boolean
  readonly earrings?: boolean
  readonly age?: 'child' | 'adult' | 'elder'
}

/** A broad, natural range of skin tones. */
export const SKIN = ['#f2d5bf', '#e5bb9b', '#d5a07c', '#bf845f', '#9f6849', '#7c4e35', '#5b3826'] as const
export const HAIR = ['#1b1512', '#3a281e', '#5a3a25', '#8a5a35', '#c49a62', '#d8d0c6', '#7a3320'] as const
/** Event attire: black, midnight, wine, olive, champagne, bronze, ivory, plum. */
export const ATTIRE = ['#17191d', '#24344a', '#5a2a33', '#3d4836', '#c8ae84', '#77553a', '#e7dfd1', '#3e2f4a'] as const
export const ACCENT = ['#d6b887', '#c77c70', '#a5b7a0', '#e9dcc4', '#9c7bb0'] as const

/** Muted backdrop hues; each household keeps one, singles get their own. */
export const BACKDROPS = ['#3b2f22', '#22302b', '#2c2838', '#38262b', '#242d38', '#33321f', '#2f2a26'] as const

function hash(value: string): number {
  let h = 2166136261
  for (let i = 0; i < value.length; i++) {
    h ^= value.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return h >>> 0
}

const pick = <T,>(list: readonly T[], seed: number) => list[seed % list.length]

const HAIRS: readonly HairStyle[] = ['short', 'side-part', 'curly', 'close', 'long', 'wavy', 'bob', 'bun', 'ponytail']
const ATTIRES: readonly Attire[] = ['suit-tie', 'suit-bow', 'kurta', 'blazer', 'shirt', 'dress-v', 'dress-boat', 'saree']

/** Illustrative traits chosen for the demonstration guests, for a varied, considered gallery. */
const DEMO: Record<string, PortraitTraits> = {
  anika: { skin: 3, hair: 'long', hairColor: 0, attire: 'saree', attireColor: 2, accent: 0, earrings: true },
  rohan: { skin: 3, hair: 'side-part', hairColor: 0, attire: 'kurta', attireColor: 6, accent: 0, beard: true },
  kamala: { skin: 3, hair: 'bun', hairColor: 5, attire: 'saree', attireColor: 7, accent: 0, glasses: true, earrings: true, age: 'elder' },
  chidi: { skin: 6, hair: 'close', hairColor: 0, attire: 'suit-tie', attireColor: 1, accent: 0, beard: true },
  adaeze: { skin: 5, hair: 'bob', hairColor: 0, attire: 'dress-boat', attireColor: 4, accent: 3, earrings: true },
  elsa: { skin: 0, hair: 'long', hairColor: 4, attire: 'dress-v', attireColor: 1, accent: 0, earrings: true },
  johan: { skin: 0, hair: 'short', hairColor: 3, attire: 'suit-bow', attireColor: 0, accent: 3, glasses: true },
  camille: { skin: 1, hair: 'bob', hairColor: 2, attire: 'dress-boat', attireColor: 0, accent: 0, earrings: true },
  theo: { skin: 1, hair: 'side-part', hairColor: 2, attire: 'blazer', attireColor: 3, accent: 3 },
  ines: { skin: 1, hair: 'ponytail', hairColor: 2, attire: 'dress-boat', attireColor: 6, accent: 1, age: 'child' },
  hiro: { skin: 1, hair: 'short', hairColor: 0, attire: 'suit-tie', attireColor: 0, accent: 2, glasses: true },
  yui: { skin: 1, hair: 'long', hairColor: 0, attire: 'dress-v', attireColor: 7, accent: 0, earrings: true },
  omar: { skin: 3, hair: 'short', hairColor: 0, attire: 'suit-tie', attireColor: 1, accent: 1, beard: true },
  lina: { skin: 2, hair: 'headscarf', hairColor: 0, attire: 'dress-boat', attireColor: 5, accent: 0 },
  priya: { skin: 4, hair: 'wavy', hairColor: 0, attire: 'dress-v', attireColor: 4, accent: 0, earrings: true },
  marcus: { skin: 5, hair: 'close', hairColor: 0, attire: 'blazer', attireColor: 2, accent: 3, glasses: true },
  sofia: { skin: 2, hair: 'wavy', hairColor: 1, attire: 'dress-boat', attireColor: 2, accent: 0, earrings: true },
  daniel: { skin: 0, hair: 'side-part', hairColor: 3, attire: 'shirt', attireColor: 1, accent: 3, beard: true },
  grace: { skin: 1, hair: 'bun', hairColor: 0, attire: 'dress-v', attireColor: 3, accent: 0, earrings: true },
  arjun: { skin: 4, hair: 'curly', hairColor: 0, attire: 'suit-bow', attireColor: 0, accent: 3 },
  nora: { skin: 0, hair: 'long', hairColor: 6, attire: 'dress-boat', attireColor: 3, accent: 0 },
  samuel: { skin: 6, hair: 'curly', hairColor: 0, attire: 'suit-tie', attireColor: 5, accent: 0 },
}

/** Deterministic traits for a guest: chosen ones for demonstration guests, generated otherwise. */
export function traitsFor(id: GuestId): PortraitTraits {
  const demo = id.startsWith('demo-guest-') ? DEMO[id.slice('demo-guest-'.length)] : undefined
  if (demo) return demo
  const h = hash(id)
  const hair = pick(HAIRS, h >>> 3)
  const attire = pick(ATTIRES, h >>> 7)
  return {
    skin: (h >>> 1) % SKIN.length,
    hair,
    hairColor: (h >>> 11) % 5,
    attire,
    attireColor: (h >>> 13) % ATTIRE.length,
    accent: (h >>> 17) % ACCENT.length,
    beard: ['short', 'close', 'side-part', 'curly'].includes(hair) && (h >>> 19) % 3 === 0,
    glasses: (h >>> 21) % 4 === 0,
    earrings: (h >>> 23) % 2 === 0,
  }
}

/** Backdrop hue for a household (or an independent guest). */
export function backdropFor(key: string): string {
  return pick(BACKDROPS, hash(key) >>> 2)
}

/** Hex colour mix: t = 0 gives a, t = 1 gives b. */
export function mix(a: string, b: string, t: number): string {
  const pa = parseInt(a.slice(1), 16)
  const pb = parseInt(b.slice(1), 16)
  const ch = (shift: number) => Math.round(((pa >> shift) & 255) * (1 - t) + ((pb >> shift) & 255) * t)
  return `#${((ch(16) << 16) | (ch(8) << 8) | ch(0)).toString(16).padStart(6, '0')}`
}
