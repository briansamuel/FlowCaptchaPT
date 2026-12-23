// Đóng gói app vào thư mục MỚI release-YYYYMMDD-HHMM mỗi lần build.
// App production chạy thẳng từ <thư mục release>/win-unpacked — build vào thư mục cố định sẽ ghi đè
// exe / backend đang chạy (file bị khoá, bản chạy bị hỏng nửa chừng).
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const d = new Date()
const pad = n => String(n).padStart(2, '0')
const out = `release-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}`
if (fs.existsSync(path.join(root, out))) {
  console.error(`${out} đã tồn tại — chờ sang phút sau rồi build lại`)
  process.exit(1)
}
console.log(`Output: ${out}`)
const r = spawnSync('npx', ['electron-builder', '--win', '--x64', `-c.directories.output=${out}`],
  { cwd: root, stdio: 'inherit', shell: true })
process.exit(r.status ?? 1)
