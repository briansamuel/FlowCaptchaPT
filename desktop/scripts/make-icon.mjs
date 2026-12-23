// Sinh build/icon.png 256x256: icon "Key" — o vuong bo goc nen trang nga, chia khoa cam, cham den.
// Cung hinh voi src/renderer/components/AppLogo.tsx (viewBox 256). Doi mau/hinh o ca hai noi.
import { deflateSync } from 'node:zlib'
import { mkdirSync, writeFileSync } from 'node:fs'

const S = 256
const TILE = [255, 247, 237]  // #FFF7ED
const KEY = [234, 88, 12]     // #EA580C
const DOT = [15, 23, 42]      // #0F172A
const EDGE = [15, 23, 42]     // vien toi mo 12% de o vuong nen sang khong chim vao taskbar sang

const crcTable = Array.from({ length: 256 }, (_, n) => {
  let c = n
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
  return c >>> 0
})
const crc32 = buf => {
  let c = 0xffffffff
  for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}
const chunk = (type, data) => {
  const len = Buffer.alloc(4)
  len.writeUInt32BE(data.length)
  const td = Buffer.concat([Buffer.from(type), data])
  const crc = Buffer.alloc(4)
  crc.writeUInt32BE(crc32(td))
  return Buffer.concat([len, td, crc])
}

// --- hinh hoc (toa do viewBox 256) ---
const R = 56
const tileDist = (x, y) => { // khoang cach co dau toi bien o vuong bo goc (<0: ben trong)
  const qx = Math.abs(x - 128) - (128 - R)
  const qy = Math.abs(y - 128) - (128 - R)
  return Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - R
}
const segDist = (x, y, ax, ay, bx, by) => {
  const dx = bx - ax, dy = by - ay
  const t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
  return Math.hypot(x - ax - t * dx, y - ay - t * dy)
}
const isKey = (x, y) =>
  Math.abs(Math.hypot(x - 88, y - 128) - 40) <= 11 ||       // vong chia khoa (r40, net 22)
  segDist(x, y, 128, 128, 208, 128) <= 10 ||                // than
  segDist(x, y, 172, 128, 172, 158) <= 10 ||                // rang 1
  segDist(x, y, 200, 128, 200, 150) <= 10                   // rang 2
const isDot = (x, y) => Math.hypot(x - 88, y - 128) <= 12

// Mau tai mot diem lay mau: [r,g,b,a] hoac null (trong suot).
function sample(x, y) {
  const d = tileDist(x, y)
  if (d > 0) return null
  if (isDot(x, y)) return [...DOT, 1]
  if (isKey(x, y)) return [...KEY, 1]
  if (d > -1) return [...TILE.map((c, i) => c * 0.88 + EDGE[i] * 0.12), 1]
  return [...TILE, 1]
}

const N = 4 // 4x4 sieu lay mau / pixel -> khu rang cua
const scale = 256 / S
const raw = Buffer.alloc((S * 4 + 1) * S)
for (let py = 0; py < S; py++) {
  raw[py * (S * 4 + 1)] = 0
  for (let px = 0; px < S; px++) {
    let r = 0, g = 0, b = 0, a = 0
    for (let sy = 0; sy < N; sy++) {
      for (let sx = 0; sx < N; sx++) {
        const c = sample((px + (sx + 0.5) / N) * scale, (py + (sy + 0.5) / N) * scale)
        if (!c) continue
        r += c[0]; g += c[1]; b += c[2]; a += 1
      }
    }
    const i = py * (S * 4 + 1) + 1 + px * 4
    if (a) { raw[i] = Math.round(r / a); raw[i + 1] = Math.round(g / a); raw[i + 2] = Math.round(b / a) }
    raw[i + 3] = Math.round((a / (N * N)) * 255)
  }
}

const ihdr = Buffer.alloc(13)
ihdr.writeUInt32BE(S, 0)
ihdr.writeUInt32BE(S, 4)
ihdr[8] = 8
ihdr[9] = 6
const png = Buffer.concat([
  Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
  chunk('IHDR', ihdr),
  chunk('IDAT', deflateSync(raw)),
  chunk('IEND', Buffer.alloc(0)),
])
mkdirSync('build', { recursive: true })
writeFileSync('build/icon.png', png)
console.log('build/icon.png')
