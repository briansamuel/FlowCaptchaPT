import { useEffect, useState } from 'react'

/** Ban nhap cua mot form cau hinh: biet da sua chua, hoan tac duoc.
 *  `rev` tang moi lan nap lai tu nguon — dung lam `key` cho editor co state rieng (KeyValueEditor). */
export function useDraft<T extends object>(source: T) {
  const [draft, setDraft] = useState<T>(source)
  const [rev, setRev] = useState(0)
  const sourceJson = JSON.stringify(source)
  // Chi nap lai khi NOI DUNG nguon doi: getState() tra object moi moi lan refresh,
  // so sanh theo tham chieu se xoa mat phan nguoi dung dang sua.
  useEffect(() => { setDraft(source); setRev(r => r + 1) }, [sourceJson])
  const set = <K extends keyof T>(k: K, v: T[K]) => setDraft(x => ({ ...x, [k]: v }))
  const reset = () => { setDraft(source); setRev(r => r + 1) }
  const dirty = JSON.stringify(draft) !== sourceJson
  return { draft, set, reset, dirty, rev }
}
