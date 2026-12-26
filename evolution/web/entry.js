;(() => {
  const link = document.createElement('a')
  link.href = '/hub/evolution'
  link.id = 'hub-evolution-link'
  link.textContent = '自进化中心 ↗'
  link.style.cssText =
    'position:fixed;right:18px;bottom:56px;z-index:90;background:#fff;color:#245851;border:1px solid #c9dcd8;border-radius:18px;padding:6px 12px;font:500 13px system-ui;text-decoration:none;box-shadow:0 2px 8px #24144a12'
  let last,
    checked = 0,
    pending = false
  async function update() {
    const token = localStorage.getItem('qwenpaw_auth_token')
    if (!token || location.pathname.includes('/login')) {
      last = null
      link.remove()
      return
    }
    if (pending || (token === last && Date.now() - checked < 60000)) return
    if (last !== token) link.remove()
    pending = true
    try {
      const r = await fetch('/api/hub/evolution/me', {
        headers: { Authorization: 'Bearer ' + token },
        cache: 'no-store',
        redirect: 'error',
      })
      if (r.ok && token === localStorage.getItem('qwenpaw_auth_token')) {
        if (!link.isConnected) document.body.append(link)
      } else link.remove()
      last = token
      checked = Date.now()
    } catch {
      link.remove()
    } finally {
      pending = false
    }
  }
  update()
  addEventListener('storage', update)
  addEventListener('focus', update)
  setInterval(update, 2500)
})()
