import { AnimatePresence, motion } from 'motion/react'
import { memo, useMemo } from 'react'

import {
  atmosphereLabel,
  eventTypeLabel,
  formatDraftDate,
  parseGuestCount,
  type EventDraftFields,
} from '../../state/eventDraft'
import { EventScene } from './EventScene'

const EASE = [0.22, 1, 0.36, 1] as const

/**
 * The live "arched window": an illustrated scene for the chosen event type,
 * tinted by the chosen atmosphere, with the details typeset beneath it like
 * an invitation as they are entered. Purely a reflection of the local draft.
 */

/** A few dots of light on the floor that scale (gently) with the guest count. */
function GuestLights({ count }: { readonly count: number }) {
  const n = Math.min(34, Math.max(3, Math.round(Math.sqrt(count) * 2.2)))
  const dots = useMemo(
    () =>
      Array.from({ length: n }, (_, i) => {
        const ring = i % 2
        const t = (i + 0.5) / n
        const a = Math.PI * (0.08 + t * 0.84)
        return {
          x: 120 - Math.cos(a) * (ring ? 96 : 76),
          y: (ring ? 288 : 276) - Math.sin(a) * (ring ? 6 : 4),
          delay: i * 0.035,
        }
      }),
    [n],
  )
  return (
    <g>
      {dots.map((d, i) => (
        <circle
          key={`${n}-${i}`}
          className="scene__dot"
          style={{ animationDelay: `${d.delay}s` }}
          cx={d.x}
          cy={d.y}
          r="1.7"
          fill="#f5e2b8"
        />
      ))}
    </g>
  )
}

interface EventPreviewProps {
  readonly fields: EventDraftFields
}

function EventPreviewImpl({ fields }: EventPreviewProps) {
  const scene = fields.eventType ?? 'none'
  const guests = parseGuestCount(fields.guestCount)
  const name = fields.name.trim()
  const venue = [fields.venueName.trim(), fields.venueAddress.trim()].filter(Boolean).join(', ')
  const when = formatDraftDate(fields.date, fields.startTime)

  const details: { key: string; text: string }[] = []
  if (when) details.push({ key: 'when', text: when })
  if (venue) details.push({ key: 'venue', text: venue })
  if (guests !== null)
    details.push({
      key: 'guests',
      text: `For ${guests.toLocaleString()} ${guests === 1 ? 'guest' : 'guests'}`,
    })
  const mood = atmosphereLabel(fields.atmosphere)
  if (mood) details.push({ key: 'mood', text: mood })

  return (
    <figure className="preview" data-mood={fields.atmosphere ?? 'none'} aria-label="Live preview of your event">
      <div className="preview__window" aria-hidden="true">
        <AnimatePresence initial={false}>
          <motion.div
            key={scene}
            className="preview__scene"
            initial={{ opacity: 0, scale: 1.06, filter: 'blur(6px)' }}
            animate={{ opacity: 1, scale: 1, filter: 'blur(0px)', transition: { duration: 1.1, ease: EASE } }}
            exit={{ opacity: 0, transition: { duration: 0.6 } }}
          >
            <EventScene scene={scene} overlay={guests !== null ? <GuestLights count={guests} /> : null} />
          </motion.div>
        </AnimatePresence>
        <div className="preview__mood" />
      </div>

      <figcaption className="preview__card">
        <p className="preview__eyebrow">{eventTypeLabel(fields.eventType) ?? 'Your occasion'}</p>
        <p className={`preview__name${name ? '' : ' preview__name--empty'}`}>
          {name || 'A gathering yet to be named'}
        </p>
        <span className="preview__ornament" aria-hidden="true" />
        <ul className="preview__details">
          <AnimatePresence initial={false}>
            {details.map((d) => (
              <motion.li
                key={d.key}
                layout="position"
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0, transition: { duration: 0.6, ease: EASE } }}
                exit={{ opacity: 0, transition: { duration: 0.2 } }}
              >
                {d.text}
              </motion.li>
            ))}
          </AnimatePresence>
        </ul>
        <p className="preview__draft">Local draft · not saved</p>
      </figcaption>
    </figure>
  )
}

export const EventPreview = memo(EventPreviewImpl)
