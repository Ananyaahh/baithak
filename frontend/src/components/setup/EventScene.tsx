import { createContext, useContext, useId, type CSSProperties, type ReactNode } from 'react'

import type { EventType } from '../../state/eventDraft'

/**
 * Illustrated event scenes inside an arched frame (the "arched window"
 * motif of the setup studio). Pure SVG + CSS: no images, no WebGL.
 *
 * The same scene is drawn small on the event-type options and large in the
 * live preview, so choosing an option visibly "opens the window" onto it.
 * Ambient motion (candle flicker, drifting confetti, twinkling lights) uses
 * CSS classes that are disabled under prefers-reduced-motion.
 */

export type SceneKey = EventType | 'none'

interface Palette {
  readonly top: string
  readonly bottom: string
  readonly glow: string
  readonly glowOpacity: number
  readonly glowAt: readonly [number, number]
}

const PALETTES: Record<SceneKey, Palette> = {
  none: { top: '#1d2023', bottom: '#131517', glow: '#d6b887', glowOpacity: 0.12, glowAt: [120, 200] },
  wedding: { top: '#2b241e', bottom: '#15120e', glow: '#ffd9a3', glowOpacity: 0.5, glowAt: [120, 205] },
  birthday: { top: '#2c1c26', bottom: '#150e13', glow: '#ebb6a4', glowOpacity: 0.38, glowAt: [120, 190] },
  corporate: { top: '#1b2530', bottom: '#0f1419', glow: '#d4dde6', glowOpacity: 0.26, glowAt: [120, 120] },
  'family-gathering': { top: '#2f2116', bottom: '#160f0a', glow: '#ffbe73', glowOpacity: 0.5, glowAt: [120, 210] },
  celebration: { top: '#13251f', bottom: '#0a1310', glow: '#ebd29a', glowOpacity: 0.42, glowAt: [120, 190] },
  other: { top: '#1f2421', bottom: '#111412', glow: '#c8d4c2', glowOpacity: 0.3, glowAt: [120, 185] },
}

const ARCH = 'M0 300 V120 A120 120 0 0 1 240 120 V300 Z'
const ARCH_OUTLINE = 'M1 300 V120 A119 119 0 0 1 239 120 V300'

/* ---- Small deterministic helpers -------------------------------------- */

function seeded(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = Math.imul(a ^ (a >>> 15), a | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

/** Per-SVG id of the shared linen gradient (ids must be unique in the page). */
const LinenId = createContext('linen')
function useLinen(): string {
  return `url(#${useContext(LinenId)})`
}

const delay = (s: number): CSSProperties => ({ animationDelay: `${s}s` })

function Flame({ x, y, scale = 1, d = 0 }: { x: number; y: number; scale?: number; d?: number }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${scale})`}>
      <circle r="9" fill="#ffcf8a" opacity="0.18" />
      <path
        className="scene__flame"
        style={delay(d)}
        d="M0 -9 C3 -5 3.6 -1.5 2.6 1 C1.8 3 -1.8 3 -2.6 1 C-3.6 -1.5 -3 -5 0 -9 Z"
        fill="#ffe2ad"
      />
    </g>
  )
}

function Candle({ x, base, h, d = 0, color = '#f1e4cc' }: { x: number; base: number; h: number; d?: number; color?: string }) {
  return (
    <g>
      <rect x={x - 2.2} y={base - h} width="4.4" height={h} rx="1.2" fill={color} />
      <Flame x={x} y={base - h - 3} scale={0.85} d={d} />
    </g>
  )
}

/* ---- Scenes ------------------------------------------------------------ */

function Wedding() {
  const linen = useLinen()
  const flowers: ReactNode[] = []
  const rand = seeded(11)
  const n = 17
  for (let i = 0; i < n; i++) {
    const a = Math.PI + 0.18 + (i / (n - 1)) * (Math.PI - 0.36)
    const r = 108 - (i % 2) * 6
    const x = 120 + Math.cos(a) * r
    const y = 122 + Math.sin(a) * r
    const big = 6 + rand() * 4
    const tone = i % 3 === 0 ? '#e8c9bd' : i % 3 === 1 ? '#f3e9da' : '#d9b6a8'
    flowers.push(
      <g key={i}>
        <ellipse cx={x - 7} cy={y + 3} rx="6" ry="2.4" fill="#6f7d64" transform={`rotate(${(a * 180) / Math.PI} ${x - 7} ${y + 3})`} />
        <circle cx={x} cy={y} r={big} fill={tone} />
        <circle cx={x} cy={y} r={big * 0.45} fill="#c59f86" opacity="0.55" />
      </g>,
    )
  }
  return (
    <>
      {flowers}
      {/* Hanging floral strands */}
      {[62, 178].map((x) => (
        <g key={x} opacity="0.9">
          <line x1={x} y1="46" x2={x} y2="128" stroke="#7d8a70" strokeWidth="0.8" />
          {[70, 88, 106, 124].map((y, j) => (
            <circle key={y} cx={x + (j % 2 ? 2 : -2)} cy={y} r={3.4 - j * 0.4} fill={j % 2 ? '#f3e9da' : '#e2c0b3'} />
          ))}
        </g>
      ))}
      {/* Linen-draped table */}
      <rect x="26" y="226" width="188" height="9" rx="2" fill="#efe5d4" />
      <path d="M26 235 H214 V300 H26 Z" fill={linen} />
      <path d="M60 235 Q62 268 56 300 M120 235 V300 M180 235 Q178 268 184 300" stroke="#cbbca5" strokeWidth="0.7" opacity="0.6" fill="none" />
      {/* Candelabra */}
      <path d="M78 226 Q120 214 162 226" stroke="#c4a06a" strokeWidth="1.6" fill="none" />
      <rect x="117.5" y="200" width="5" height="26" fill="#c4a06a" />
      <Candle x={78} base={222} h={20} d={0.1} />
      <Candle x={99} base={216} h={28} d={0.6} />
      <Candle x={120} base={198} h={34} d={0.3} />
      <Candle x={141} base={216} h={28} d={0.9} />
      <Candle x={162} base={222} h={20} d={0.4} />
      {/* Petals */}
      {[[44, 230], [70, 231], [168, 229], [196, 231], [150, 232]].map(([x, y], i) => (
        <ellipse key={i} cx={x} cy={y} rx="2.6" ry="1.3" fill="#e3bdb0" transform={`rotate(${i * 40} ${x} ${y})`} />
      ))}
    </>
  )
}

function Birthday() {
  const rand = seeded(23)
  const colors = ['#c27b8a', '#5f8c91', '#d2ad6e', '#e8d9c4']
  const confetti = Array.from({ length: 28 }, (_, i) => {
    const x = 14 + rand() * 212
    const y = 30 + rand() * 170
    const c = colors[i % colors.length]
    const rot = rand() * 180
    return (
      <rect
        key={i}
        className="scene__drift"
        style={delay(-rand() * 9)}
        x={x}
        y={y}
        width={i % 3 === 0 ? 3 : 5}
        height={i % 3 === 0 ? 3 : 2}
        rx="0.6"
        fill={c}
        opacity="0.75"
        transform={`rotate(${rot} ${x} ${y})`}
      />
    )
  })
  return (
    <>
      {/* Balloons */}
      {[
        [58, 92, '#a8657a', 0],
        [80, 70, '#4f7d82', 1.2],
        [184, 84, '#c9a265', 0.6],
      ].map(([x, y, c, d]) => (
        <g key={String(c)} className="scene__float" style={delay(d as number)}>
          <path d={`M${x} ${(y as number) + 20} Q${(x as number) + 4} ${(y as number) + 60} ${(x as number) - 2} ${(y as number) + 110}`} stroke="#d6b887" strokeWidth="0.6" fill="none" opacity="0.6" />
          <ellipse cx={x as number} cy={y as number} rx="15" ry="19" fill={c as string} />
          <ellipse cx={(x as number) - 5} cy={(y as number) - 7} rx="4" ry="6" fill="#fff" opacity="0.18" />
        </g>
      ))}
      {confetti}
      {/* Cake on a brass stand */}
      <ellipse cx="120" cy="252" rx="62" ry="7" fill="#b8915a" />
      <rect x="116" y="252" width="8" height="30" fill="#9c7b4c" />
      <ellipse cx="120" cy="284" rx="26" ry="4" fill="#9c7b4c" />
      <rect x="76" y="208" width="88" height="44" rx="5" fill="#f2e7d6" />
      <rect x="90" y="176" width="60" height="34" rx="5" fill="#efe2cf" />
      <rect x="103" y="152" width="34" height="26" rx="4" fill="#ecdcc6" />
      {[222, 192, 166].map((y, i) => (
        <rect key={y} x={[76, 90, 103][i]} y={y} width={[88, 60, 34][i]} height="2.4" fill="#c9a46a" />
      ))}
      {[[96, 238], [118, 240], [140, 236], [106, 198], [132, 199]].map(([x, y], i) => (
        <circle key={i} cx={x} cy={y} r="2.4" fill="#c27b8a" opacity="0.8" />
      ))}
      <Candle x={111} base={152} h={14} d={0.2} color="#e9c7cf" />
      <Candle x={120} base={152} h={17} d={0.7} color="#cde0e0" />
      <Candle x={129} base={152} h={14} d={0.45} color="#efd9a8" />
    </>
  )
}

function Corporate() {
  const chairs: ReactNode[] = []
  for (let i = 0; i < 5; i++) {
    const t = i / 4
    const y = 198 + t * 48
    const leftX = 72 - t * 30
    const rightX = 168 + t * 30
    const s = 0.6 + t * 0.55
    chairs.push(
      <rect key={`l${i}`} x={leftX - 9 * s} y={y - 6 * s} width={10 * s} height={14 * s} rx={2 * s} fill="#2e3a46" stroke="#4e5e6c" strokeWidth="0.5" />,
      <rect key={`r${i}`} x={rightX - s} y={y - 6 * s} width={10 * s} height={14 * s} rx={2 * s} fill="#2e3a46" stroke="#4e5e6c" strokeWidth="0.5" />,
    )
  }
  return (
    <>
      {/* Perspective floor lines */}
      {[-90, -45, 0, 45, 90].map((dx) => (
        <line key={dx} x1={120 + dx * 0.25} y1="170" x2={120 + dx * 1.6} y2="300" stroke="#c8d2dc" strokeWidth="0.4" opacity="0.18" />
      ))}
      {/* Presentation screen with a thin brass rule */}
      <rect x="62" y="74" width="116" height="66" rx="2" fill="#223040" stroke="#c9ab78" strokeWidth="0.8" />
      <line x1="76" y1="96" x2="140" y2="96" stroke="#c8d2dc" strokeWidth="1.4" opacity="0.55" />
      <line x1="76" y1="108" x2="160" y2="108" stroke="#c8d2dc" strokeWidth="0.8" opacity="0.3" />
      <line x1="76" y1="118" x2="126" y2="118" stroke="#c8d2dc" strokeWidth="0.8" opacity="0.3" />
      <circle cx="160" cy="92" r="6" fill="none" stroke="#c9ab78" strokeWidth="0.8" />
      {/* Pendant lights */}
      {[78, 120, 162].map((x, i) => (
        <g key={x}>
          <line x1={x} y1="0" x2={x} y2="150" stroke="#8796a4" strokeWidth="0.5" />
          <circle className="scene__halo" style={delay(i * 0.8)} cx={x} cy="158" r="14" fill="#f4e6c8" opacity="0.14" />
          <path d={`M${x - 9} 158 Q${x} 144 ${x + 9} 158 Z`} fill="#c9ab78" />
          <ellipse cx={x} cy="158.5" rx="6" ry="1.6" fill="#fff4dc" />
        </g>
      ))}
      {/* Long table */}
      <polygon points="88,186 152,186 196,262 44,262" fill="#e6e1d7" />
      <polygon points="44,262 196,262 196,268 44,268" fill="#bfb8aa" />
      {[0.25, 0.5, 0.75].map((t) => (
        <g key={t}>
          <ellipse cx={120 - (32 + t * 44) * 0.55} cy={186 + t * 76} rx={3 + t * 3} ry={1.2 + t} fill="#c9ab78" opacity="0.8" />
          <ellipse cx={120 + (32 + t * 44) * 0.55} cy={186 + t * 76} rx={3 + t * 3} ry={1.2 + t} fill="#c9ab78" opacity="0.8" />
        </g>
      ))}
      {chairs}
    </>
  )
}

function FamilyGathering() {
  const linen = useLinen()
  const bulbs: ReactNode[] = []
  for (let i = 0; i <= 12; i++) {
    const t = i / 12
    // Quadratic catenary from (0,58) to (240,58) via (120,102).
    const x = 2 * (1 - t) * t * 120 + t * t * 240
    const y = (1 - t) * (1 - t) * 58 + 2 * (1 - t) * t * 102 + t * t * 58
    bulbs.push(
      <g key={i}>
        <circle className="scene__halo" style={delay(i * 0.37)} cx={x} cy={y + 5} r="6" fill="#ffcf8a" opacity="0.25" />
        <circle cx={x} cy={y + 5} r="2.3" fill="#ffe1ad" />
      </g>,
    )
  }
  return (
    <>
      <path d="M0 58 Q120 102 240 58" stroke="#6b5a45" strokeWidth="0.8" fill="none" />
      {bulbs}
      {/* Olive branches at the edges */}
      {[[18, 168, 1], [222, 176, -1]].map(([x, y, dir]) => (
        <g key={x} transform={`translate(${x} ${y}) scale(${dir} 1)`}>
          <path d="M0 0 Q10 -30 4 -70" stroke="#5d6a52" strokeWidth="1.2" fill="none" />
          {[-12, -26, -40, -54, -66].map((yy, j) => (
            <ellipse key={yy} cx={j % 2 ? 9 : -2} cy={yy} rx="7" ry="2.6" fill="#7c8a6c" transform={`rotate(${j % 2 ? -30 : 30} ${j % 2 ? 9 : -2} ${yy})`} />
          ))}
        </g>
      ))}
      {/* Chairs behind */}
      {[70, 102, 138, 170].map((x) => (
        <rect key={x} x={x - 9} y="184" width="18" height="24" rx="5" fill="#4a3a2b" />
      ))}
      {/* Round table */}
      <ellipse cx="120" cy="222" rx="80" ry="22" fill="#efe3cf" />
      <path d="M40 222 Q42 262 48 300 H192 Q198 262 200 222 Q120 250 40 222 Z" fill={linen} />
      {/* Lantern and candles */}
      <rect x="111" y="186" width="18" height="28" rx="3" fill="none" stroke="#b8915a" strokeWidth="1.4" />
      <path d="M109 186 L120 178 L131 186 Z" fill="#b8915a" />
      <Flame x={120} y={204} scale={1.1} d={0.2} />
      <Candle x={92} base={222} h={10} d={0.5} />
      <Candle x={148} base={222} h={12} d={0.8} />
      {/* Chairs in front */}
      {[58, 182].map((x) => (
        <rect key={x} x={x - 12} y="246" width="24" height="40" rx="7" fill="#5b4632" />
      ))}
    </>
  )
}

function Celebration() {
  const rand = seeded(31)
  const coupe = (x: number, y: number, key: string) => (
    <g key={key} transform={`translate(${x} ${y})`}>
      <path d="M-13 0 Q0 11 13 0 Z" fill="#e6c98a" />
      <path d="M-13 0 Q0 11 13 0" stroke="#f6e7c4" strokeWidth="0.8" fill="none" />
      <line x1="0" y1="8" x2="0" y2="20" stroke="#e9dcc2" strokeWidth="1.1" />
      <ellipse cx="0" cy="21" rx="6" ry="1.5" fill="#e9dcc2" />
    </g>
  )
  const rows = [
    { n: 4, y: 236 },
    { n: 3, y: 212 },
    { n: 2, y: 188 },
    { n: 1, y: 164 },
  ]
  return (
    <>
      {/* Sparkles */}
      {Array.from({ length: 14 }, (_, i) => {
        const x = 20 + rand() * 200
        const y = 30 + rand() * 130
        const s = 0.5 + rand() * 0.8
        return (
          <path
            key={i}
            className="scene__twinkle"
            style={delay(rand() * 4)}
            transform={`translate(${x} ${y}) scale(${s})`}
            d="M0 -7 L1.4 -1.4 L7 0 L1.4 1.4 L0 7 L-1.4 1.4 L-7 0 L-1.4 -1.4 Z"
            fill="#f1dca6"
          />
        )
      })}
      {/* Bottle pouring */}
      <g transform="translate(158 104) rotate(38)">
        <rect x="-7" y="-30" width="14" height="40" rx="5" fill="#1f3a2f" stroke="#3e6050" strokeWidth="0.6" />
        <rect x="-3" y="-44" width="6" height="16" rx="2" fill="#1f3a2f" />
        <rect x="-3.4" y="-46" width="6.8" height="6" fill="#c9a46a" />
        <rect x="-7" y="-14" width="14" height="10" fill="#e8dcc2" opacity="0.85" />
      </g>
      <path d="M131 128 Q126 142 120 160" stroke="#f3dfa9" strokeWidth="1.2" fill="none" opacity="0.8" />
      {/* Coupe tower */}
      {rows.map((row) =>
        Array.from({ length: row.n }, (_, i) => coupe(120 + (i - (row.n - 1) / 2) * 28, row.y, `${row.y}-${i}`)),
      )}
      <rect x="54" y="258" width="132" height="5" rx="1.5" fill="#b8915a" />
      {/* Rising bubbles */}
      {Array.from({ length: 10 }, (_, i) => (
        <circle
          key={i}
          className="scene__rise"
          style={delay(-rand() * 6)}
          cx={70 + rand() * 100}
          cy={250}
          r={0.8 + rand() * 1.2}
          fill="#fff3d1"
          opacity="0.7"
        />
      ))}
    </>
  )
}

function Other() {
  return (
    <>
      <ellipse cx="120" cy="262" rx="70" ry="10" fill="none" stroke="#a5b7a0" strokeWidth="0.6" opacity="0.4" />
      <path d="M60 262 Q120 252 180 262" stroke="#a5b7a0" strokeWidth="0.5" opacity="0.3" fill="none" />
      {/* Sage sprig */}
      <g transform="translate(150 246)">
        <path d="M0 10 Q12 -8 30 -16" stroke="#7f8f78" strokeWidth="1" fill="none" />
        {[[8, 0], [16, -7], [24, -12]].map(([x, y], i) => (
          <ellipse key={i} cx={x} cy={y} rx="6" ry="2.4" fill="#a5b7a0" transform={`rotate(-35 ${x} ${y})`} />
        ))}
      </g>
      {/* Single candle on a tall brass stand */}
      <ellipse cx="120" cy="256" rx="20" ry="4" fill="#9c7b4c" />
      <rect x="117.5" y="190" width="5" height="66" fill="#b8915a" />
      <ellipse cx="120" cy="190" rx="13" ry="3" fill="#b8915a" />
      <rect x="114" y="150" width="12" height="40" rx="2" fill="#f1e4cc" />
      <Flame x={120} y={145} scale={1.6} d={0.3} />
    </>
  )
}

function Empty() {
  const rand = seeded(5)
  return (
    <>
      {Array.from({ length: 12 }, (_, i) => (
        <circle
          key={i}
          className="scene__twinkle"
          style={delay(rand() * 5)}
          cx={30 + rand() * 180}
          cy={70 + rand() * 190}
          r={0.8 + rand()}
          fill="#d6b887"
          opacity="0.5"
        />
      ))}
      <path d="M120 176 L126 182 L120 188 L114 182 Z" fill="none" stroke="#d6b887" strokeWidth="0.8" opacity="0.6" />
      <line x1="92" y1="182" x2="108" y2="182" stroke="#d6b887" strokeWidth="0.5" opacity="0.4" />
      <line x1="132" y1="182" x2="148" y2="182" stroke="#d6b887" strokeWidth="0.5" opacity="0.4" />
    </>
  )
}

const CONTENT: Record<SceneKey, () => ReactNode> = {
  none: Empty,
  wedding: Wedding,
  birthday: Birthday,
  corporate: Corporate,
  'family-gathering': FamilyGathering,
  celebration: Celebration,
  other: Other,
}

interface EventSceneProps {
  readonly scene: SceneKey
  readonly className?: string
  /** Extra SVG drawn above the scene (inside the arch), e.g. guest dots. */
  readonly overlay?: ReactNode
}

export function EventScene({ scene, className, overlay }: EventSceneProps) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, '')
  const p = PALETTES[scene]
  const Content = CONTENT[scene]
  const id = (name: string) => `${name}-${uid}`

  return (
    <svg
      viewBox="0 0 240 300"
      className={`scene scene--${scene}${className ? ` ${className}` : ''}`}
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <clipPath id={id('arch')}>
          <path d={ARCH} />
        </clipPath>
        <linearGradient id={id('bg')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={p.top} />
          <stop offset="1" stopColor={p.bottom} />
        </linearGradient>
        <radialGradient id={id('glow')}>
          <stop offset="0" stopColor={p.glow} stopOpacity={p.glowOpacity} />
          <stop offset="1" stopColor={p.glow} stopOpacity="0" />
        </radialGradient>
        <radialGradient id={id('vignette')} cx="0.5" cy="0.45" r="0.75">
          <stop offset="0.55" stopColor="#000" stopOpacity="0" />
          <stop offset="1" stopColor="#000" stopOpacity="0.55" />
        </radialGradient>
        <linearGradient id={id('linen')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#e3d8c4" />
          <stop offset="1" stopColor="#8f8676" />
        </linearGradient>
      </defs>
      <g clipPath={`url(#${id('arch')})`}>
        <rect width="240" height="300" fill={`url(#${id('bg')})`} />
        <circle className="scene__glow" cx={p.glowAt[0]} cy={p.glowAt[1]} r="140" fill={`url(#${id('glow')})`} />
        <g className="scene__content">
          <LinenId.Provider value={id('linen')}>
            <Content />
          </LinenId.Provider>
        </g>
        {overlay}
        <rect width="240" height="300" fill={`url(#${id('vignette')})`} />
      </g>
      <path className="scene__frame" d={ARCH_OUTLINE} fill="none" />
      <path className="scene__outline" d={ARCH_OUTLINE} fill="none" pathLength={1} />
    </svg>
  )
}
