/**
 * A small, dependency-free reader for the first worksheet of an .xlsx file.
 *
 * An .xlsx file is a zip of XML parts. This reads the zip's central directory,
 * inflates the few parts it needs with the browser's own DecompressionStream,
 * and turns the first sheet into rows of cell text — the same shape the CSV
 * parser produces, so both feed one import path. Everything stays in the
 * browser. Formulas are read as their last saved value; formatting, merged
 * cells and further sheets are ignored.
 */

export const XLSX_MAX_BYTES = 2 * 1024 * 1024
/** Guard against zip bombs: no single part may inflate beyond this. */
const MAX_PART_BYTES = 16 * 1024 * 1024
const MAX_ROWS = 2000
const MAX_COLUMNS = 60

export class XlsxError extends Error {}

interface ZipEntry {
  readonly method: number
  readonly compressedSize: number
  readonly size: number
  readonly localOffset: number
}

function readEntries(buf: DataView<ArrayBuffer>): Map<string, ZipEntry> {
  // End of central directory: scan back over a possible trailing comment.
  let eocd = -1
  for (let i = buf.byteLength - 22; i >= Math.max(0, buf.byteLength - 22 - 0xffff); i--) {
    if (buf.getUint32(i, true) === 0x06054b50) {
      eocd = i
      break
    }
  }
  if (eocd < 0) throw new XlsxError('This is not a valid .xlsx file.')
  const count = buf.getUint16(eocd + 10, true)
  let at = buf.getUint32(eocd + 16, true)
  const decoder = new TextDecoder()
  const entries = new Map<string, ZipEntry>()
  for (let n = 0; n < count; n++) {
    if (at + 46 > buf.byteLength || buf.getUint32(at, true) !== 0x02014b50)
      throw new XlsxError('This .xlsx file looks damaged.')
    const nameLength = buf.getUint16(at + 28, true)
    const extraLength = buf.getUint16(at + 30, true)
    const commentLength = buf.getUint16(at + 32, true)
    const name = decoder.decode(new Uint8Array(buf.buffer, buf.byteOffset + at + 46, nameLength))
    entries.set(name, {
      method: buf.getUint16(at + 10, true),
      compressedSize: buf.getUint32(at + 20, true),
      size: buf.getUint32(at + 24, true),
      localOffset: buf.getUint32(at + 42, true),
    })
    at += 46 + nameLength + extraLength + commentLength
  }
  return entries
}

async function inflate(bytes: Uint8Array<ArrayBuffer>): Promise<Uint8Array> {
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate-raw'))
  const reader = stream.getReader()
  const chunks: Uint8Array[] = []
  let total = 0
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    total += value.byteLength
    if (total > MAX_PART_BYTES) {
      await reader.cancel()
      throw new XlsxError('This spreadsheet is too large to read here.')
    }
    chunks.push(value)
  }
  const out = new Uint8Array(total)
  let offset = 0
  for (const c of chunks) {
    out.set(c, offset)
    offset += c.byteLength
  }
  return out
}

async function readPart(buf: DataView<ArrayBuffer>, entries: Map<string, ZipEntry>, name: string): Promise<string | null> {
  const entry = entries.get(name)
  if (!entry) return null
  if (entry.size > MAX_PART_BYTES) throw new XlsxError('This spreadsheet is too large to read here.')
  const at = entry.localOffset
  if (at + 30 > buf.byteLength || buf.getUint32(at, true) !== 0x04034b50) throw new XlsxError('This .xlsx file looks damaged.')
  const start = at + 30 + buf.getUint16(at + 26, true) + buf.getUint16(at + 28, true)
  if (start + entry.compressedSize > buf.byteLength) throw new XlsxError('This .xlsx file looks damaged.')
  const raw = new Uint8Array(buf.buffer.slice(buf.byteOffset + start, buf.byteOffset + start + entry.compressedSize))
  let bytes: Uint8Array
  if (entry.method === 0) bytes = raw
  else if (entry.method === 8) bytes = await inflate(raw)
  else throw new XlsxError('This .xlsx file uses a compression this browser cannot read.')
  return new TextDecoder().decode(bytes)
}

function parseXml(text: string): Document {
  const doc = new DOMParser().parseFromString(text, 'application/xml')
  if (doc.getElementsByTagName('parsererror').length > 0) throw new XlsxError('This .xlsx file looks damaged.')
  return doc
}

const byTag = (node: Document | Element, tag: string) => Array.from(node.getElementsByTagNameNS('*', tag))

/** Concatenated text of all <t> runs, skipping phonetic hints. */
function runText(node: Element): string {
  return byTag(node, 't')
    .filter((t) => t.parentElement?.localName !== 'rPh')
    .map((t) => t.textContent ?? '')
    .join('')
}

function columnIndex(ref: string | null, fallback: number): number {
  const letters = ref?.match(/^[A-Z]+/i)?.[0]
  if (!letters) return fallback
  let n = 0
  for (const ch of letters.toUpperCase()) n = n * 26 + (ch.charCodeAt(0) - 64)
  return n - 1
}

/** The path of the first worksheet, following the workbook's relationships. */
async function firstSheetPath(buf: DataView<ArrayBuffer>, entries: Map<string, ZipEntry>): Promise<string> {
  const fallback = 'xl/worksheets/sheet1.xml'
  const workbook = await readPart(buf, entries, 'xl/workbook.xml')
  const rels = await readPart(buf, entries, 'xl/_rels/workbook.xml.rels')
  if (workbook && rels) {
    const sheet = byTag(parseXml(workbook), 'sheet')[0]
    const rid =
      sheet?.getAttributeNS('http://schemas.openxmlformats.org/officeDocument/2006/relationships', 'id') ??
      sheet?.getAttribute('r:id')
    const rel = byTag(parseXml(rels), 'Relationship').find((r) => r.getAttribute('Id') === rid)
    const target = rel?.getAttribute('Target')
    if (target) {
      const path = target.startsWith('/') ? target.slice(1) : `xl/${target.replace(/^\.\//, '')}`
      if (entries.has(path)) return path
    }
  }
  if (entries.has(fallback)) return fallback
  throw new XlsxError('No worksheet was found in this file.')
}

/** Rows of cell text from the first worksheet. */
export async function readXlsxRows(file: Blob): Promise<string[][]> {
  if (typeof DecompressionStream === 'undefined')
    throw new XlsxError('This browser cannot read .xlsx files. Export the sheet as CSV instead.')
  const buf = new DataView(await file.arrayBuffer())
  const entries = readEntries(buf)
  const sharedXml = await readPart(buf, entries, 'xl/sharedStrings.xml')
  const shared = sharedXml ? byTag(parseXml(sharedXml), 'si').map(runText) : []
  const sheetXml = await readPart(buf, entries, await firstSheetPath(buf, entries))
  if (!sheetXml) throw new XlsxError('No worksheet was found in this file.')

  const rows: string[][] = []
  for (const row of byTag(parseXml(sheetXml), 'row')) {
    if (rows.length >= MAX_ROWS) break
    const rowNumber = Number(row.getAttribute('r'))
    const index = Number.isInteger(rowNumber) && rowNumber > 0 ? rowNumber - 1 : rows.length
    if (index >= MAX_ROWS) break
    const cells: string[] = []
    byTag(row, 'c').forEach((c, i) => {
      const col = columnIndex(c.getAttribute('r'), i)
      if (col >= MAX_COLUMNS) return
      const type = c.getAttribute('t')
      const v = byTag(c, 'v')[0]?.textContent ?? ''
      let text: string
      if (type === 's') text = shared[Number(v)] ?? ''
      else if (type === 'inlineStr') text = byTag(c, 'is')[0] ? runText(byTag(c, 'is')[0]) : ''
      else if (type === 'b') text = v === '1' ? 'TRUE' : 'FALSE'
      else text = v
      cells[col] = text
    })
    while (rows.length < index) rows.push([])
    rows[index] = Array.from(cells, (c) => c ?? '')
  }
  return rows
}
