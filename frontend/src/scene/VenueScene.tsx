import { useCursor } from '@react-three/drei'
import { Canvas } from '@react-three/fiber'
import { memo } from 'react'

import { TABLES, type SampleTable } from '../data/sampleVenue'
import { useVenue, venueStore } from '../state/venueStore'
import { CameraRig } from './CameraRig'
import { GuestMarkers } from './GuestMarkers'
import { Lighting } from './Lighting'
import { PALETTE } from './palette'
import { RelationshipLines } from './RelationshipLines'
import { Table, type TableHighlight } from './Table'
import { VenueModel } from './VenueModel'

/**
 * Interactive seating-studio scene: selectable tables, guest markers and
 * relationship lines, wired to the venue store. Not used by the introduction
 * (see IntroScene); kept for the future seating studio.
 */

function highlightOf(id: SampleTable['id']): TableHighlight {
  const s = venueStore.getState()
  if (s.selectedTableId === id) return 'selected'
  if (s.hoveredTableId === id) return 'hover'
  return 'none'
}

function StudioTableImpl({ table, index, reducedMotion }: { readonly table: SampleTable; readonly index: number; readonly reducedMotion: boolean }) {
  return (
    <Table
      position={table.position}
      index={index}
      reducedMotion={reducedMotion}
      getHighlight={() => highlightOf(table.id)}
      onHoverChange={(hovered) => {
        if (hovered) venueStore.hoverTable(table.id)
        else if (venueStore.getState().hoveredTableId === table.id) venueStore.hoverTable(null)
      }}
      onSelect={() => venueStore.toggleTable(table.id)}
    />
  )
}

const StudioTable = memo(StudioTableImpl)

function PointerCursor() {
  const hovering = useVenue((s) => s.hoveredTableId !== null || s.hoveredGuestId !== null)
  useCursor(hovering)
  return null
}

export interface VenueSceneProps {
  readonly reducedMotion: boolean
}

export default function VenueScene({ reducedMotion }: VenueSceneProps) {
  return (
    <Canvas
      shadows="percentage"
      dpr={[1, 1.75]}
      gl={{ antialias: true, powerPreference: 'high-performance' }}
      camera={{ fov: 30, near: 0.5, far: 90, position: [12, 11, 12] }}
      onPointerMissed={() => venueStore.clear()}
    >
      <color attach="background" args={[PALETTE.background]} />

      <Lighting />
      <VenueModel />
      {TABLES.map((t, i) => (
        <StudioTable key={t.id} table={t} index={i} reducedMotion={reducedMotion} />
      ))}
      <GuestMarkers reducedMotion={reducedMotion} />
      <RelationshipLines reducedMotion={reducedMotion} />

      <CameraRig reducedMotion={reducedMotion} />
      <PointerCursor />
    </Canvas>
  )
}
