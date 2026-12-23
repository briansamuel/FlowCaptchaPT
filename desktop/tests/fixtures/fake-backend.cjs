// Backend giả cho test Manager: "instance --port N" / "mint --port N".
const http = require('node:http')
const args = process.argv.slice(2)
const mode = args[0]
const port = Number(args[args.indexOf('--port') + 1])
console.log(`fake ${mode} port=${port} base=${process.env.FC_BASE_DIR || process.env.FM_BASE_DIR}`)
if (process.env.FAKE_CRASH) {
  console.error('boom')
  process.exit(3)
}
http
  .createServer((req, res) => {
    res.setHeader('content-type', 'application/json')
    if (req.url === '/api/health' || req.url === '/health') return res.end('{"status":"ok"}')
    if (req.url.startsWith('/api/flow/v3/captcha/status')) return res.end('{"success":true,"ready":true,"cdpPort":1}')
    res.statusCode = 404
    res.end('{}')
  })
  .listen(port, '127.0.0.1')
