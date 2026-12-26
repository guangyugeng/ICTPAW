// This asset is injected only by the Hub console handler.
(() => {
  const link = document.createElement("a");
  link.href = "/hub/sop";
  link.textContent = "SOP 工作流 ↗";
  link.style.cssText =
    "position:fixed;right:18px;bottom:14px;z-index:90;background:#fff;color:#40358b;border:1px solid #d8d4eb;border-radius:18px;padding:6px 12px;font:500 13px system-ui;text-decoration:none;box-shadow:0 2px 8px #24144a12";
  function update() {
    if (
      localStorage.getItem("qwenpaw_auth_token") &&
      !location.pathname.includes("/login")
    ) {
      if (!link.isConnected) document.body.append(link);
    } else link.remove();
  }
  update();
  window.addEventListener("storage", update);
  window.setInterval(update, 2500);
})();
