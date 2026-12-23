// Icon "Key": cung hinh voi scripts/make-icon.mjs (build/icon.png). Doi mau o ca hai noi.
export const LOGO_COLORS = { tile: '#FFF7ED', key: '#EA580C', dot: '#0F172A', edge: '#0F172A' }

export function AppLogo({ size = 32, className = '' }: { size?: number; className?: string }) {
  const c = LOGO_COLORS
  return (
    <svg width={size} height={size} viewBox="0 0 256 256" className={`shrink-0 ${className}`} aria-hidden="true">
      <rect width="256" height="256" rx="56" fill={c.tile} />
      <rect x="0.5" y="0.5" width="255" height="255" rx="55.5" fill="none" stroke={c.edge} strokeOpacity="0.12" />
      <circle cx="88" cy="128" r="40" fill="none" stroke={c.key} strokeWidth="22" />
      <path d="M128 128 H208 M172 128 V158 M200 128 V150" fill="none" stroke={c.key} strokeWidth="20" strokeLinecap="round" />
      <circle cx="88" cy="128" r="12" fill={c.dot} />
    </svg>
  )
}
