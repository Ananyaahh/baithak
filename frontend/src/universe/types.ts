import type { ReactNode } from 'react'

import type { Rsvp } from '../state/guests/model'

/**
 * Renderer-agnostic description of a guest constellation. Both the spatial
 * (WebGL) and the chart (SVG) renderers draw exactly this, so the view can be
 * reused by later seating pages without depending on guest-editing state.
 */

/** Visual role of a node in the current focus. */
export type NodeState =
  | 'idle'
  | 'selected'
  | 'household'
  | 'prefer'
  | 'apart'
  | 'candidate'
  | 'target'
  | 'invalid'
  | 'dim'
  | 'muted'

export interface UniverseNode {
  readonly id: string
  readonly label: string
  readonly rsvp: Rsvp
  readonly x: number
  readonly y: number
  readonly z: number
  readonly state: NodeState
}

export type EmphasisState = 'idle' | 'active' | 'dim'

export interface UniverseCluster {
  readonly id: string
  readonly name: string
  readonly seatTogether: boolean
  readonly memberIds: readonly string[]
  readonly state: EmphasisState
}

/** `prefer` is one-way (from → to); `mutual` is both ways; `preview` is a link being composed. */
export type LinkKind = 'prefer' | 'mutual' | 'apart' | 'preview-prefer' | 'preview-apart' | 'preview-household'

export interface UniverseLink {
  readonly id: string
  readonly kind: LinkKind
  readonly from: string
  readonly to: string
  readonly state: EmphasisState
}

export interface UniverseView {
  readonly nodes: readonly UniverseNode[]
  readonly clusters: readonly UniverseCluster[]
  readonly links: readonly UniverseLink[]
  /** Radius that contains every node, for framing. */
  readonly radius: number
}

export interface Position2 {
  readonly x: number
  readonly z: number
}

export interface UniverseRendererProps {
  readonly view: UniverseView
  /** Guest the camera or chart should frame; null frames everyone. */
  readonly focusId: string | null
  readonly hoveredId: string | null
  readonly reducedMotion: boolean
  /** Show every guest's name, not only those in focus. */
  readonly showAllLabels: boolean
  /** Changing this value re-frames the whole universe. */
  readonly frameToken: number
  readonly onHover: (id: string | null) => void
  readonly onActivate: (id: string) => void
  readonly onBackground: () => void
  /** Guests repositioned by dragging, in layout coordinates. */
  readonly onMove: (positions: Readonly<Record<string, Position2>>) => void
  /** Compact identity preview for the hovered guest. */
  readonly renderPreview: (id: string) => ReactNode
}

/** States whose names are shown even when not all labels are on. */
export const LABELLED_STATES: ReadonlySet<NodeState> = new Set([
  'selected',
  'household',
  'prefer',
  'apart',
  'target',
])
