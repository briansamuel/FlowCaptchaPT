// Kiểm tra app Electron đang chạy với --remote-debugging-port: chạy JS trong renderer, chụp màn hình.
// node --experimental-websocket scripts/cdp-check.mjs <port> <out.png> [jsExpr | @file.js]
import { readFileSync, writeFileSync } from 'node:fs'

const [port = '9333', out = 'shot.png', exprArg = 'typeof window.api'] = process.argv.slice(2)
const expr = exprArg.startsWith('@') ? readFileSync(exprArg.slice(1), 'utf8') : exprArg
const deadline = Date.now() + 30000
let page
while (!page && Date.now() < deadline) {
  try {
    const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()
    page = list.find(p => p.type === 'page')
  } catch { /* chưa sẵn sàng */ }
  if (!page) await new Promise(r => setTimeout(r, 500))
}
if (!page) { console.error('no page'); process.exit(1) }

const ws = new WebSocket(page.webSocketDebuggerUrl)
await new Promise(r => ws.addEventListener('open', r, { once: true }))
let id = 0
const pending = new Map()
ws.addEventListener('message', ev => {
  const msg = JSON.parse(ev.data)
  if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id) }
})
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })) })

await new Promise(r => setTimeout(r, 2500))
const ev = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true })
console.log('eval:', JSON.stringify(ev.result?.result?.value ?? ev.result, null, 1))
if (out === '-') { ws.close(); process.exit(0) } // cửa sổ ẩn dưới tray thì captureScreenshot không bao giờ trả về
await new Promise(r => setTimeout(r, 800))
const shot = await send('Page.captureScreenshot', { format: 'png' })
writeFileSync(out, Buffer.from(shot.result.data, 'base64'))
console.log('screenshot:', out)
ws.close()
