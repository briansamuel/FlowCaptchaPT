import { describe, expect, it } from 'vitest'
import { chromeArgs } from '../src/main/chrome'

describe('chromeArgs', () => {
  it('đúng flag như setup.md', () => {
    expect(chromeArgs({ dataDir: 'D:\\FC', profileDir: 'chrome-profile-05', cdpPort: 19684, port: 8903, url: 'about:blank' })).toEqual([
      '--user-data-dir=D:\\FC\\chrome-profile-05',
      '--remote-debugging-port=19684',
      '--no-first-run',
      '--no-default-browser-check',
      '--password-store=basic',
      '--disable-sync',
      '--window-size=1280,900',
      '--window-name=chrome-profile-05 | :8903 | CDP 19684',
      'about:blank',
    ])
  })
  it('có proxyServer → thêm --proxy-server', () => {
    const args = chromeArgs({ dataDir: 'D:\\FC', profileDir: 'p', cdpPort: 19684, port: 8903, url: 'about:blank', proxyServer: 'http://127.0.0.1:29684' })
    expect(args).toContain('--proxy-server=http://127.0.0.1:29684')
    expect(args[args.length - 1]).toBe('about:blank')
  })
})
