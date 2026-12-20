import { memo, useId } from 'react'

import { ACCENT, ATTIRE, HAIR, PORTRAIT_SOURCES, SKIN, mix, traitsFor, type PortraitTraits } from './traits'

interface GuestPortraitProps {
  readonly guestId: string
  /** Backdrop hue (usually the household's). */
  readonly backdrop: string
  readonly className?: string
}

/**
 * A guest's portrait in a 4:5 frame. Renders a registered photograph when one
 * exists (PORTRAIT_SOURCES), otherwise a local SVG illustration. Decorative:
 * the surrounding control carries the guest's accessible name.
 */
export const GuestPortrait = memo(function GuestPortrait({ guestId, backdrop, className }: GuestPortraitProps) {
  const src = PORTRAIT_SOURCES[guestId]
  if (src)
    return <img className={className} src={src} alt="" aria-hidden="true" draggable={false} />
  return <Illustration traits={traitsFor(guestId)} backdrop={backdrop} className={className} />
})

const IVORY_SHIRT = '#efe8dc'
const SHADE = '#2a1a12'

function Illustration({
  traits: t,
  backdrop,
  className,
}: {
  readonly traits: PortraitTraits
  readonly backdrop: string
  readonly className?: string
}) {
  const id = useId().replace(/:/g, '')
  const skin = SKIN[t.skin]
  const hair = HAIR[t.hairColor]
  const attire = ATTIRE[t.attireColor]
  const accent = ACCENT[t.accent]
  const shade = mix(skin, SHADE, 0.28)
  const neck = mix(skin, SHADE, 0.22)
  const dark = mix(attire, '#000000', 0.38)
  const scarf = mix(accent, '#3a2c20', 0.35)
  const isDress = t.attire === 'dress-v' || t.attire === 'dress-boat' || t.attire === 'saree'
  const figure = t.age === 'child' ? 'translate(13 30) scale(0.79)' : undefined

  return (
    <svg className={className} viewBox="0 0 120 150" aria-hidden="true" focusable="false" preserveAspectRatio="xMidYMid slice">
      <defs>
        <radialGradient id={`${id}-bg`} cx="0.42" cy="0.36" r="0.85">
          <stop offset="0" stopColor={mix(backdrop, '#e8c98f', 0.38)} />
          <stop offset="0.5" stopColor={backdrop} />
          <stop offset="1" stopColor={mix(backdrop, '#000000', 0.55)} />
        </radialGradient>
        <linearGradient id={`${id}-skin`} x1="0" y1="0" x2="1" y2="0.35">
          <stop offset="0" stopColor={mix(skin, '#fff3e0', 0.2)} />
          <stop offset="0.55" stopColor={skin} />
          <stop offset="1" stopColor={shade} />
        </linearGradient>
        <linearGradient id={`${id}-cloth`} x1="0" y1="0" x2="1" y2="0.4">
          <stop offset="0" stopColor={mix(attire, '#fff3e0', 0.14)} />
          <stop offset="1" stopColor={dark} />
        </linearGradient>
        <linearGradient id={`${id}-vig`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0.55" stopColor="#000" stopOpacity="0" />
          <stop offset="1" stopColor="#000" stopOpacity="0.5" />
        </linearGradient>
      </defs>

      <rect width="120" height="150" fill={`url(#${id}-bg)`} />
      <ellipse cx="38" cy="46" rx="46" ry="40" fill="#f3d9a8" opacity="0.08" />

      <g transform={figure}>
        {/* Hair behind the head */}
        {t.hair === 'long' && (
          <path d="M37 62 C35 40 47 32 60 32 C73 32 85 40 83 62 L87 118 C80 124 72 112 68 100 L52 100 C48 112 40 124 33 118 Z" fill={hair} />
        )}
        {t.hair === 'wavy' && (
          <path d="M37 60 C34 40 47 31 60 31 C73 31 86 40 83 60 C88 72 82 80 88 92 C92 104 84 116 78 112 C72 108 70 100 68 96 L52 96 C50 100 48 108 42 112 C36 116 28 104 32 92 C38 80 32 72 37 60 Z" fill={hair} />
        )}
        {t.hair === 'bob' && (
          <path d="M37 62 C35 40 47 32 60 32 C73 32 85 40 83 62 L84 88 C78 92 73 86 72 80 L48 80 C47 86 42 92 36 88 Z" fill={hair} />
        )}
        {t.hair === 'ponytail' && <path d="M74 46 C89 50 91 74 84 92 C80 82 80 66 72 56 Z" fill={hair} />}

        {/* Neck and shoulders */}
        <path d="M53 80 L53 98 Q60 104 67 98 L67 80 Z" fill={neck} />
        {isDress && <path d="M16 150 C18 126 30 108 46 103 L74 103 C90 108 102 126 104 150 Z" fill={`url(#${id}-skin)`} />}

        {(t.attire === 'suit-tie' || t.attire === 'suit-bow' || t.attire === 'blazer') && (
          <>
            <path d="M12 150 C14 124 26 108 44 103 L60 118 L76 103 C94 108 106 124 108 150 Z" fill={`url(#${id}-cloth)`} />
            <path
              d="M46 103 L60 128 L74 103 L68 101 L60 112 L52 101 Z"
              fill={t.attire === 'blazer' ? mix(accent, '#1a1a1a', 0.55) : IVORY_SHIRT}
            />
            <path d="M46 104 L56 134 M74 104 L64 134" stroke={dark} strokeWidth="1.3" fill="none" />
            {t.attire === 'suit-tie' && <path d="M58 113 L62 113 L64 134 L60 139 L56 134 Z" fill={mix(accent, '#2a2018', 0.25)} />}
            {t.attire === 'suit-bow' && (
              <path d="M52.5 108 L59 111 L52.5 114.5 Z M67.5 108 L61 111 L67.5 114.5 Z M58.6 109.6 h2.8 v2.8 h-2.8 Z" fill="#111" />
            )}
          </>
        )}
        {t.attire === 'shirt' && (
          <>
            <path d="M12 150 C14 124 26 108 44 103 L76 103 C94 108 106 124 108 150 Z" fill={`url(#${id}-cloth)`} />
            <path d="M46 103 L54 114 L60 106 L66 114 L74 103 L66 100 L60 104 L54 100 Z" fill={mix(attire, '#ffffff', 0.16)} />
            <path d="M60 106 L60 150" stroke={dark} strokeWidth="0.8" />
          </>
        )}
        {t.attire === 'kurta' && (
          <>
            <path d="M12 150 C14 124 26 108 44 103 L76 103 C94 108 106 124 108 150 Z" fill={`url(#${id}-cloth)`} />
            <path d="M50 101 C55 105 65 105 70 101 L70 105.5 C65 109.5 55 109.5 50 105.5 Z" fill={accent} />
            <path d="M60 108 L60 146" stroke={accent} strokeWidth="1" strokeDasharray="1.2 2.4" />
          </>
        )}
        {t.attire === 'dress-v' && (
          <path d="M18 150 C22 126 32 112 44 109 L60 128 L76 109 C88 112 98 126 102 150 Z" fill={`url(#${id}-cloth)`} />
        )}
        {(t.attire === 'dress-boat' || t.attire === 'saree') && (
          <path d="M16 150 C20 124 30 111 42 109 C52 112 68 112 78 109 C90 111 100 124 104 150 Z" fill={`url(#${id}-cloth)`} />
        )}
        {t.attire === 'saree' && (
          <path
            d="M70 108 C80 112 92 128 100 150 L78 150 C74 134 64 120 56 112 Z"
            fill={mix(attire, '#ffffff', 0.1)}
            stroke={accent}
            strokeWidth="1.2"
          />
        )}
        {isDress && t.earrings && <path d="M50 109 Q60 117 70 109" stroke={accent} strokeWidth="0.9" fill="none" opacity="0.85" />}

        {/* Headscarf drape sits over the shoulders */}
        {t.hair === 'headscarf' && (
          <path d="M33 70 C30 40 46 30 60 30 C74 30 90 40 87 70 C88 90 84 102 96 120 L24 120 C36 102 32 90 33 70 Z" fill={scarf} />
        )}

        {/* Head */}
        {t.hair !== 'headscarf' && (
          <>
            <ellipse cx="41.5" cy="66" rx="3" ry="5" fill={shade} />
            <ellipse cx="78.5" cy="66" rx="3" ry="5" fill={shade} />
          </>
        )}
        <ellipse cx="60" cy="64" rx="18.5" ry="22.5" fill={`url(#${id}-skin)`} />
        <circle cx="50" cy="73" r="3.6" fill="#e07a6a" opacity="0.12" />
        <circle cx="70" cy="73" r="3.6" fill="#e07a6a" opacity="0.12" />

        {/* Features */}
        <path d="M49.5 59.5 Q53 57.6 56.5 59.2 M63.5 59.2 Q67 57.6 70.5 59.5" stroke={mix(hair, SHADE, 0.3)} strokeWidth="1.3" strokeLinecap="round" fill="none" opacity="0.85" />
        <ellipse cx="53" cy="65" rx="1.7" ry="2" fill="#1d1410" />
        <ellipse cx="67" cy="65" rx="1.7" ry="2" fill="#1d1410" />
        <circle cx="53.6" cy="64.3" r="0.5" fill="#fff" opacity="0.7" />
        <circle cx="67.6" cy="64.3" r="0.5" fill="#fff" opacity="0.7" />
        <path d="M60 66 Q58.6 71.5 60.2 73 Q61.6 73.4 62.4 72.6" stroke={mix(skin, SHADE, 0.45)} strokeWidth="0.9" fill="none" opacity="0.6" />
        <path d="M55.5 77.5 Q60 80.4 64.5 77.5" stroke={mix(skin, '#7a2e2a', 0.5)} strokeWidth="1.5" strokeLinecap="round" fill="none" />
        {t.age === 'elder' && (
          <path d="M47 64.5 l-2.4 1.2 M47.2 66.4 l-2.2 0.4 M73 64.5 l2.4 1.2 M72.8 66.4 l2.2 0.4" stroke={shade} strokeWidth="0.6" opacity="0.7" />
        )}
        {t.beard && (
          <>
            <path d="M43 68 C44 84 52 90 60 90 C68 90 76 84 77 68 C74 78 68 82.5 60 82.5 C52 82.5 46 78 43 68 Z" fill={hair} opacity="0.92" />
            <path d="M55 75.6 Q60 73.4 65 75.6 Q60 77 55 75.6 Z" fill={hair} />
          </>
        )}

        {/* Hair in front */}
        {t.hair === 'short' && <path d="M41 64 C39 44 49 36 61 36 C73 36 81 44 79 62 C76 52 71 47 61 46.5 C51 46 44 52 41 64 Z" fill={hair} />}
        {t.hair === 'side-part' && (
          <path d="M41 66 C37 44 49 34 62 34 C75 34 82 43 79 60 C73 48 62 44 51 47.5 C46 50 43 56 41 66 Z" fill={hair} />
        )}
        {t.hair === 'close' && (
          <path d="M42.5 58 C42 44 51 39.5 60 39.5 C69 39.5 78 44 77.5 58 C72 50 66 47.5 60 47.5 C54 47.5 48 50 42.5 58 Z" fill={hair} opacity="0.92" />
        )}
        {t.hair === 'curly' && (
          <g fill={hair}>
            <path d="M42 60 C41 46 50 40 60 40 C70 40 79 46 78 60 C74 52 68 49 60 49 C52 49 46 52 42 60 Z" />
            {[
              [44, 54, 6.5],
              [47, 45, 7],
              [54, 39.5, 7.5],
              [62, 37.5, 8],
              [70, 40, 7.5],
              [76, 47, 7],
              [78, 55, 6],
            ].map(([cx, cy, r]) => (
              <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r={r} />
            ))}
          </g>
        )}
        {t.hair === 'long' && <path d="M41 62 C41 45 51 37 60 37 C70 37 79 45 79 62 C74 50 66 46 58 49 C52 51 45 55 41 62 Z" fill={hair} />}
        {t.hair === 'wavy' && (
          <path d="M41 62 C40 44 50 35 61 36 C72 36 80 44 79 60 C75 51 70 47 63 47 C58 52 50 52 44 58 C43 59 42 60 41 62 Z" fill={hair} />
        )}
        {t.hair === 'bob' && <path d="M41 60 C41 44 50 36 60 36 C70 36 79 44 79 60 C76 54 72 52 70 51 L50 51 C47 52 43 55 41 60 Z" fill={hair} />}
        {(t.hair === 'bun' || t.hair === 'ponytail') && (
          <>
            {t.hair === 'bun' && <circle cx="60" cy="31" r="8.5" fill={hair} />}
            <path d="M41.5 62 C40 45 50 38 60 38 C70 38 80 45 78.5 62 C75 50 68 45 60 45 C52 45 45 50 41.5 62 Z" fill={hair} />
          </>
        )}
        {t.hair === 'headscarf' && (
          <>
            <path d="M40 67 C39 46 49 37.5 60 37.5 C71 37.5 81 46 80 67 C80 52 72 43 60 43 C48 43 40 52 40 67 Z" fill={mix(scarf, '#000000', 0.15)} />
            <path d="M44 90 C52 98 68 98 76 90" stroke={mix(scarf, '#000000', 0.25)} strokeWidth="1" fill="none" />
          </>
        )}
        {t.hair !== 'headscarf' && t.hair !== 'close' && (
          <path d="M48 42 Q58 37 70 41" stroke="#fff" strokeOpacity="0.13" strokeWidth="2" fill="none" strokeLinecap="round" />
        )}

        {/* Accessories */}
        {t.glasses && (
          <g stroke={t.age === 'elder' ? '#c9a86a' : '#2b2420'} strokeWidth="1" fill="#ffffff" fillOpacity="0.06">
            <circle cx="53" cy="65" r="4.8" />
            <circle cx="67" cy="65" r="4.8" />
            <path d="M57.8 65 Q60 63.6 62.2 65" fill="none" />
          </g>
        )}
        {t.earrings && t.hair !== 'headscarf' && (
          <g fill={accent}>
            <circle cx="41.5" cy="73" r="1.4" />
            <circle cx="78.5" cy="73" r="1.4" />
          </g>
        )}

        {/* Warm key light from the left */}
        <path d="M42.5 54 C40.5 66 43 78 50 84.5" stroke="#f6dcaa" strokeOpacity="0.38" strokeWidth="1.2" fill="none" strokeLinecap="round" />
        <path d="M18 150 C20 128 30 112 44 106" stroke="#f6dcaa" strokeOpacity="0.22" strokeWidth="1.2" fill="none" />
      </g>

      <rect width="120" height="150" fill={`url(#${id}-vig)`} />
    </svg>
  )
}
