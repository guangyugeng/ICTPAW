;(() => {
  if (document.getElementById('ictpaw-platform')) return
  const link = document.createElement('a')
  link.id = 'ictpaw-platform'
  link.href = '/hub/platform'
  link.textContent = '平台扩展 ↗'
  link.style.cssText =
    'position:fixed;bottom:64px;right:16px;z-index:90;font:500 13px system-ui;background:#124a46;color:#fff;padding:8px 14px;border-radius:18px;text-decoration:none'
  function update() {
    if (!localStorage.getItem('qwenpaw_auth_token') || location.pathname.includes('/login'))
      link.remove()
    else if (!link.isConnected) document.body.append(link)
  }
  update()
  setInterval(update, 3000)
})()
