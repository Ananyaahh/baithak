import * as THREE from 'three'

import { mulberry32 } from './random'

/**
 * Procedural, deterministic textures generated on a 2D canvas.
 * No image downloads are needed, and the same seed always yields the same
 * result, so the venue looks identical on every load.
 */

function makeCanvas(size: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const canvas = document.createElement('canvas')
  canvas.width = size
  canvas.height = size
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('2D canvas unavailable')
  return [canvas, ctx]
}

function finish(
  canvas: HTMLCanvasElement,
  repeat: number,
  srgb: boolean,
): THREE.CanvasTexture {
  const tex = new THREE.CanvasTexture(canvas)
  tex.wrapS = THREE.RepeatWrapping
  tex.wrapT = THREE.RepeatWrapping
  tex.repeat.set(repeat, repeat)
  tex.anisotropy = 8
  if (srgb) tex.colorSpace = THREE.SRGBColorSpace
  return tex
}

export interface FloorTextures {
  readonly map: THREE.CanvasTexture
  readonly roughnessMap: THREE.CanvasTexture
  readonly metalnessMap: THREE.CanvasTexture
}

let floorCache: FloorTextures | null = null

/**
 * Large-format charcoal stone tiles with fine brass seams.
 * One canvas tile holds a 4×4 grid of stone slabs; it is repeated over the floor.
 */
export function floorTextures(repeat = 14): FloorTextures {
  if (floorCache) return floorCache
  const size = 1024
  const grid = 4
  const cell = size / grid
  const seam = 2
  const rand = mulberry32(20261220)

  const [colorCanvas, color] = makeCanvas(size)
  const [roughCanvas, rough] = makeCanvas(size)
  const [metalCanvas, metal] = makeCanvas(size)

  metal.fillStyle = '#000'
  metal.fillRect(0, 0, size, size)

  for (let gy = 0; gy < grid; gy++) {
    for (let gx = 0; gx < grid; gx++) {
      const x = gx * cell
      const y = gy * cell
      // Slab tone: very subtle variation around a warm charcoal.
      const l = 11 + rand() * 3
      color.fillStyle = `hsl(30 5% ${l}%)`
      color.fillRect(x, y, cell, cell)
      const r = 120 + Math.floor(rand() * 40)
      rough.fillStyle = `rgb(${r},${r},${r})`
      rough.fillRect(x, y, cell, cell)

      // Soft veining inside each slab.
      const veins = 3 + Math.floor(rand() * 3)
      for (let v = 0; v < veins; v++) {
        color.strokeStyle = `hsla(35 18% ${28 + rand() * 10}% / ${0.05 + rand() * 0.07})`
        color.lineWidth = 0.6 + rand() * 1.6
        color.beginPath()
        let px = x + rand() * cell
        let py = y + rand() * cell
        color.moveTo(px, py)
        for (let s = 0; s < 6; s++) {
          px += (rand() - 0.5) * cell * 0.45
          py += (rand() - 0.5) * cell * 0.45
          px = Math.min(x + cell, Math.max(x, px))
          py = Math.min(y + cell, Math.max(y, py))
          color.lineTo(px, py)
        }
        color.stroke()
      }
    }
  }

  // Fine speckle for material grain.
  for (let i = 0; i < 9000; i++) {
    const a = rand() * 0.06
    color.fillStyle = rand() > 0.5 ? `rgba(255,240,220,${a})` : `rgba(0,0,0,${a * 1.5})`
    color.fillRect(rand() * size, rand() * size, 1.2, 1.2)
    const g = Math.floor(100 + rand() * 90)
    rough.fillStyle = `rgba(${g},${g},${g},0.35)`
    rough.fillRect(rand() * size, rand() * size, 2, 2)
  }

  // Brass seams between slabs.
  for (let i = 0; i <= grid; i++) {
    const p = i * cell
    for (const [ctx, style] of [
      [color, '#4d4232'],
      [rough, '#4a4a4a'],
      [metal, '#9a9a9a'],
    ] as const) {
      ctx.fillStyle = style
      ctx.fillRect(p - seam / 2, 0, seam, size)
      ctx.fillRect(0, p - seam / 2, size, seam)
    }
  }

  floorCache = {
    map: finish(colorCanvas, repeat, true),
    roughnessMap: finish(roughCanvas, repeat, false),
    metalnessMap: finish(metalCanvas, repeat, false),
  }
  return floorCache
}

let linenCache: THREE.CanvasTexture | null = null

/** Faint woven linen grain used as a bump map for tablecloths. */
export function linenBump(): THREE.CanvasTexture {
  if (linenCache) return linenCache
  const size = 256
  const rand = mulberry32(7)
  const [canvas, ctx] = makeCanvas(size)
  ctx.fillStyle = '#808080'
  ctx.fillRect(0, 0, size, size)
  for (let i = 0; i < size; i += 2) {
    ctx.fillStyle = `rgba(255,255,255,${0.05 + rand() * 0.08})`
    ctx.fillRect(0, i, size, 1)
    ctx.fillStyle = `rgba(0,0,0,${0.05 + rand() * 0.08})`
    ctx.fillRect(i, 0, 1, size)
  }
  linenCache = finish(canvas, 4, false)
  return linenCache
}

let plasterCache: THREE.CanvasTexture | null = null

/** Low-contrast plaster mottling for walls. */
export function plasterMap(): THREE.CanvasTexture {
  if (plasterCache) return plasterCache
  const size = 512
  const rand = mulberry32(42)
  const [canvas, ctx] = makeCanvas(size)
  ctx.fillStyle = '#262a2c'
  ctx.fillRect(0, 0, size, size)
  for (let i = 0; i < 260; i++) {
    const r = 10 + rand() * 60
    const g = ctx.createRadialGradient(0, 0, 0, 0, 0, r)
    const light = rand() > 0.5
    g.addColorStop(0, light ? 'rgba(70,66,60,0.08)' : 'rgba(10,12,14,0.1)')
    g.addColorStop(1, 'rgba(0,0,0,0)')
    ctx.save()
    ctx.translate(rand() * size, rand() * size)
    ctx.fillStyle = g
    ctx.fillRect(-r, -r, r * 2, r * 2)
    ctx.restore()
  }
  plasterCache = finish(canvas, 3, true)
  return plasterCache
}

let glowCache: THREE.CanvasTexture | null = null

/** Soft radial falloff used for restrained glows (markers, wall washes). */
export function glowTexture(): THREE.CanvasTexture {
  if (glowCache) return glowCache
  const size = 128
  const [canvas, ctx] = makeCanvas(size)
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2)
  g.addColorStop(0, 'rgba(255,255,255,1)')
  g.addColorStop(0.25, 'rgba(255,255,255,0.45)')
  g.addColorStop(0.6, 'rgba(255,255,255,0.08)')
  g.addColorStop(1, 'rgba(255,255,255,0)')
  ctx.fillStyle = g
  ctx.fillRect(0, 0, size, size)
  glowCache = new THREE.CanvasTexture(canvas)
  glowCache.colorSpace = THREE.SRGBColorSpace
  return glowCache
}
