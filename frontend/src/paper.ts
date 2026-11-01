// The ground of a card that has no poster (2026-11-01, the user: not only black — soft solids and
// gentle fades, pale enough not to suggest what the exhibition is like). Picked from the id, so an
// exhibition keeps its colour from visit to visit; neighbours differ because the hash scatters ids.

const TONES = [
  '#dfe6d8', // sage
  '#d9e3ea', // mist
  '#f0dede', // powder
  '#ece3d3', // sand
  '#e3dfee', // lilac
  '#f3edcf', // butter
  '#e2e0dc', // stone
  '#d6e8e3', // seafoam
  '#f3e0d2', // peach
  '#dde8f3', // sky
]
const INK = '#0b0b0b'

export function paper(id: number): { background: string; color: string } {
  const h = Math.imul(id, 2654435761) >>> 0
  // About one in eleven keeps the black ground it had before.
  const pick = h % (TONES.length + 1)
  if (pick === TONES.length) return { background: INK, color: '#fff' }
  const tone = TONES[pick]
  if ((h >>> 8) % 2 === 0) return { background: tone, color: INK }
  const other = TONES[(pick + 1 + ((h >>> 12) % 3)) % TONES.length]
  return { background: `linear-gradient(${150 + ((h >>> 16) % 60)}deg, ${tone}, ${other})`, color: INK }
}
