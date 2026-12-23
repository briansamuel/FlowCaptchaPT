import { useId, useState, type ChangeEvent, type ReactNode } from 'react'
import { relayPort } from '../../shared/proxy'
import type { Instance, InstanceProxy, ProxyMode, ProxyType } from '../../shared/types'
import { api } from '../api'
import { Field, Segmented, Switch } from './Field'
import { KeyValueEditor } from './KeyValueEditor'
import { Modal } from './Modal'
import { Alert, Spinner } from './ui'

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="space-y-4">
      <legend className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-500">{title}</legend>
      {children}
    </fieldset>
  )
}

export function InstanceForm({ initial, originalId, onClose }: { initial: Instance; originalId: string | null; onClose: () => void }) {
  const [f, setF] = useState<Instance>(initial)
  const [errors, setErrors] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const formId = useId()
  const set = <K extends keyof Instance>(k: K, v: Instance[K]) => setF(x => ({ ...x, [k]: v }))
  const setProxy = (p: Partial<InstanceProxy>) => setF(x => ({ ...x, proxy: { ...x.proxy, ...p } }))
  const num = (k: 'port' | 'cdpPort' | 'clearDataInterval') => (e: ChangeEvent<HTMLInputElement>) => set(k, Number(e.target.value))

  const save = async () => {
    setSaving(true)
    try {
      const r = await api.saveInstance(f, originalId)
      if (r.ok) onClose()
      else setErrors(r.errors ?? ['Lỗi không rõ'])
    } finally { setSaving(false) }
  }

  return (
    <Modal title={originalId ? `Sửa instance “${initial.name}”` : 'Thêm instance'}
      description={originalId ? `ID ${originalId}` : 'Mỗi instance là một FlowCore chạy với port, profile Chrome và DB riêng.'}
      onClose={onClose}
      footer={<>
        <button className="btn-ghost" onClick={onClose}>Huỷ</button>
        <button type="submit" form={formId} className="btn-primary" disabled={saving}>{saving && <Spinner />}{originalId ? 'Lưu thay đổi' : 'Tạo instance'}</button>
      </>}>
      <form id={formId} className="space-y-7" onSubmit={e => { e.preventDefault(); void save() }}>
        <Group title="Định danh">
          <div className="grid grid-cols-2 gap-4">
            <Field label="ID"><input className="input font-mono" value={f.id} onChange={e => set('id', e.target.value.trim())} /></Field>
            <Field label="Tên hiển thị"><input className="input" value={f.name} onChange={e => set('name', e.target.value)} /></Field>
          </div>
        </Group>
        <Group title="Mạng">
          <div className="grid grid-cols-2 gap-4">
            <Field label="Port API"><input className="input font-mono tabular-nums" type="number" value={f.port} onChange={num('port')} /></Field>
            <Field label="CDP port (Chrome)"><input className="input font-mono tabular-nums" type="number" value={f.cdpPort} onChange={num('cdpPort')} /></Field>
            <Field label="Hostname (Cloudflare Tunnel)" hint="Để trống nếu không public ra ngoài." className="col-span-2">
              <input className="input font-mono" value={f.hostname} placeholder="captcha01.example.com" onChange={e => set('hostname', e.target.value.trim())} />
            </Field>
          </div>
        </Group>
        <Group title="Lưu trữ">
          <div className="grid grid-cols-2 gap-4">
            <Field label="Thư mục profile" hint="Tương đối với thư mục dữ liệu."><input className="input font-mono" value={f.profileDir} onChange={e => set('profileDir', e.target.value)} /></Field>
            <Field label="File DB" hint="Tương đối với thư mục dữ liệu."><input className="input font-mono" value={f.dbPath} onChange={e => set('dbPath', e.target.value)} /></Field>
            <Field label="Xoá dữ liệu Chrome mỗi (phút)" hint={<>Biến <code>FC_CLEAR_DATA_INTERVAL</code>. 0 = tắt.</>}>
              <input className="input font-mono tabular-nums" type="number" min={0} value={f.clearDataInterval} onChange={num('clearDataInterval')} />
            </Field>
          </div>
        </Group>
        <Group title="Proxy">
          <div className="flex flex-wrap items-start gap-x-8 gap-y-4">
            <div>
              <span className="label">Chế độ</span>
              <Segmented label="Chế độ proxy" value={f.proxy.mode} onChange={v => setProxy({ mode: v })}
                options={[{ value: 'none', label: 'Không dùng' }, { value: 'static', label: 'Proxy tĩnh' }, { value: 'api', label: 'API xoay' }] as { value: ProxyMode; label: string }[]} />
            </div>
            {f.proxy.mode !== 'none' && (
              <div>
                <span className="label">Loại</span>
                <Segmented label="Loại proxy" value={f.proxy.type} onChange={v => setProxy({ type: v })}
                  options={[{ value: 'http', label: 'http' }, { value: 'socks5', label: 'socks5' }] as { value: ProxyType; label: string }[]} />
              </div>
            )}
          </div>
          {f.proxy.mode === 'static' && (
            <Field label="Địa chỉ proxy" hint={<>Dạng <code>host:port</code>, <code>host:port:user:pass</code>, <code>http://user:pass@host:port</code> hoặc <code>socks5://host:port</code>. Proxy có user:pass chỉ hỗ trợ HTTP — Chrome đi qua relay của instance, relay tự gửi mật khẩu.</>}>
              <input className="input font-mono" value={f.proxy.server} placeholder="1.2.3.4:8080" spellCheck={false} autoComplete="off"
                onChange={e => setProxy({ server: e.target.value })} />
            </Field>
          )}
          {f.proxy.mode === 'api' && (
            <Field label="URL API proxy xoay" hint="Định dạng proxyxoay.shop (status 100 + proxyhttp / proxysocks5). Relay tự lấy IP mới trước khi proxy hết hạn, không restart Chrome.">
              <input className="input font-mono" value={f.proxy.apiUrl} placeholder="https://proxyxoay.shop/api/get.php?key=…" spellCheck={false} autoComplete="off"
                onChange={e => setProxy({ apiUrl: e.target.value })} />
            </Field>
          )}
          {f.proxy.mode !== 'none' && (
            <p className="text-xs leading-relaxed text-slate-500">
              Chrome của instance đi qua relay <code>127.0.0.1:{relayPort(f)}</code> (CDP port + 10000); gọi Google bị chặn bằng IP thật thì backend gọi lại qua cùng proxy.
              Áp dụng khi start instance — đang chạy thì lưu xong bấm Restart.
            </p>
          )}
        </Group>
        <Group title="Hành vi">
          <div className="grid grid-cols-2 gap-4">
            <Switch label="Dùng mint-service chung" description="Lấy token reCAPTCHA từ mint-service thay vì Chrome riêng." checked={f.useMint} onChange={v => set('useMint', v)} />
            <Switch label="Bật khi Start all" description="Khởi động cùng lệnh Start all." checked={f.autoStart} onChange={v => set('autoStart', v)} />
          </div>
        </Group>
        <Group title="Biến môi trường thêm (FC_…)">
          <KeyValueEditor prefix="FC" value={f.extraEnv} onChange={v => set('extraEnv', v)} />
        </Group>
        {errors.length > 0 && (
          <Alert variant="danger" title="Chưa lưu được">
            <ul className="list-disc space-y-0.5 pl-4">{errors.map(e => <li key={e}>{e}</li>)}</ul>
          </Alert>
        )}
      </form>
    </Modal>
  )
}
