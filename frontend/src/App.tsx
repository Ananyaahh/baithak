import { useCallback, useEffect, useMemo, useReducer, useState } from 'react'

import type { Stage, StageStatus } from './components/journey/JourneyNav'
import { EventSetup } from './pages/EventSetup'
import { GuestUniverse } from './pages/GuestUniverse'
import { Introduction } from './pages/Introduction'
import { Workspace } from './pages/Workspace'
import { EMPTY_DRAFT, eventDraftReducer } from './state/eventDraft'
import { EMPTY_UNIVERSE, type GuestId } from './state/guests/model'
import { guestUniverseReducer } from './state/guests/reducer'
import type { ServerConnection } from './state/seating/api'
import type { SeatingResult } from './state/seating/model'
import { demoVenue, totalSeats } from './state/venue/model'
import { venueReducer } from './state/venue/reducer'
import type { Position2 } from './universe/types'

/**
 * The whole Baithak journey:
 *   1 Introduction → 2 Event → 3 Guests → 4 Venue → 5 Seating → 6 Review.
 *
 * Every draft lives here, above the pages, so moving back and forth never
 * loses anything. Nothing is persisted: a reload starts afresh. The backend
 * is only called from Pages 5 and 6, through its documented endpoints.
 */
function App() {
  const [stage, setStage] = useState<Stage>('introduction')
  const [draft, dispatch] = useReducer(eventDraftReducer, EMPTY_DRAFT)
  const [setupStep, setSetupStep] = useState(0)
  const [guests, guestDispatch] = useReducer(guestUniverseReducer, EMPTY_UNIVERSE)
  const [positions, setPositions] = useState<Readonly<Record<GuestId, Position2>>>({})
  const [layout, layoutDispatch] = useReducer(venueReducer, undefined, demoVenue)
  const [seating, setSeating] = useState<SeatingResult | null>(null)
  const [includeInvited, setIncludeInvited] = useState(false)
  const [connection, setConnection] = useState<ServerConnection | null>(null)
  const [revision, setRevision] = useState<number | null>(null)

  const navigate = useCallback((s: Stage) => {
    setStage(s)
    window.scrollTo({ top: 0 })
  }, [])

  // Keep the browser's Back button inside the journey.
  useEffect(() => {
    if (window.location.hash.slice(1) !== stage) window.history.pushState({ stage }, '', `#${stage}`)
  }, [stage])
  useEffect(() => {
    const onPop = (e: PopStateEvent) => {
      const s = (e.state as { stage?: Stage } | null)?.stage
      if (s) setStage(s)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  const status = useMemo<Partial<Record<Stage, StageStatus>>>(() => {
    const f = draft.fields
    return {
      'event-setup': { note: f.name.trim() ? f.name.trim().slice(0, 18) : undefined, done: !!f.name.trim() && !!f.eventType },
      guests: { note: guests.guests.length ? `${guests.guests.length} guests` : undefined, done: guests.guests.length > 0 },
      venue: { note: `${layout.tables.length} tables · ${totalSeats(layout)}`, done: layout.tables.length > 0 },
      optimize: {
        note: seating
          ? seating.kind === 'server'
            ? (seating.server?.run.solver_status ?? seating.server?.run.status)
            : 'Preview'
          : undefined,
        done: !!seating,
      },
      review: { note: seating?.server?.publication ? 'Published' : undefined, done: !!seating?.server?.publication },
    }
  }, [draft.fields, guests.guests.length, layout, seating])

  switch (stage) {
    case 'introduction':
      return <Introduction onCreateEvent={() => navigate('event-setup')} />
    case 'event-setup':
      return (
        <EventSetup
          draft={draft}
          dispatch={dispatch}
          step={setupStep}
          onStepChange={setSetupStep}
          onBackToIntroduction={() => navigate('introduction')}
          onComplete={() => navigate('guests')}
          journey={{ current: 'event-setup', status, onNavigate: navigate }}
        />
      )
    case 'guests':
      return (
        <GuestUniverse
          draft={draft}
          data={guests}
          dispatch={guestDispatch}
          positions={positions}
          onPositionsChange={setPositions}
          onEditEvent={() => navigate('event-setup')}
          onContinue={() => navigate('venue')}
          journey={{ current: 'guests', status, onNavigate: navigate }}
        />
      )
    case 'venue':
    case 'optimize':
    case 'review':
      return (
        <Workspace
          stage={stage}
          draft={draft}
          guests={guests}
          layout={layout}
          layoutDispatch={layoutDispatch}
          seating={seating}
          onSeating={setSeating}
          includeInvited={includeInvited}
          onIncludeInvited={setIncludeInvited}
          connection={connection}
          onConnection={(c) => {
            setConnection(c)
            if (!c) setRevision(null)
          }}
          revision={revision}
          onRevision={setRevision}
          journeyStatus={status}
          onNavigate={navigate}
        />
      )
  }
}

export default App
