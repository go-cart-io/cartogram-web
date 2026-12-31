(() => {
  const { page } = document.currentScript.dataset;
  let preference = document.currentScript.dataset.preference;
  const status = document.getElementById("cookie-status");
  const buttons = document.querySelectorAll("[data-consent]");
  const banner = document.getElementById("cookie-consent");
  const optOutKey = "go-cart:analytics-off";
  let channel;
  try {
    if (typeof BroadcastChannel === "function") channel = new BroadcastChannel("tracking");
  } catch { /* The browser may restrict cross-tab messaging. */ }
  let withdrawals = 0;
  let frame;

  // Only a veto. The server still requires a valid HttpOnly cookie to serve the tag.
  // Cover new tabs and restores even if saving the preference fails or takes time.
  function optOutExpiry() {
    try {
      const expiry = localStorage.getItem(optOutKey);
      if (expiry === null) return null;
      if (Number(expiry) > Date.now()) return expiry;
      localStorage.removeItem(optOutKey);
    } catch { /* Storage may be unavailable. */ }
    return null;
  }

  function canMeasure() {
    return preference === "track" && !optOutExpiry();
  }

  function activeFrame() {
    return canMeasure() ? frame?.contentDocument?.defaultView : null;
  }

  function closeFrame() {
    const previous = frame;
    frame = null;
    if (!previous) return;
    previous.contentDocument?.defaultView?.stopMeasurement?.();
    previous.remove();
  }

  function beforePreview() {
    const tag = activeFrame();
    if (!tag?.finishMeasurement) {
      closeFrame();
      return;
    }
    const current = frame;
    return new Promise(resolve => {
      // The parent owns the deadline so withdrawal can remove the frame at once.
      const timer = setTimeout(done, 250);
      function done() {
        clearTimeout(timer);
        if (frame === current) closeFrame();
        resolve();
      }
      try { tag.finishMeasurement(done); } catch { done(); }
    });
  }

  function apply(choice) {
    if (choice === "do_not_track") withdrawals++;
    preference = optOutExpiry() ? "do_not_track" : choice;
    if (status) {
      status.textContent = preference === "track" ? "You have accepted analytics cookies."
        : preference === "do_not_track" ? "You have opted out of analytics."
        : "You have not chosen yet. Analytics is off.";
    }
    if (preference !== "demand_consent" && banner) banner.hidden = true;
    if (preference !== "track" || !page) {
      closeFrame();
      return;
    }
    if (!frame) {
      frame = document.createElement("iframe");
      frame.hidden = true;
      frame.title = "Analytics";
      frame.referrerPolicy = "no-referrer";
      frame.src = "/analytics/" + page;
      document.body.appendChild(frame);
    }
  }

  // No queue of actions taken before consent.
  window.Tracking = {
    canMeasure,
    download: (extension) => activeFrame()?.recordDownload?.(extension),
    generation: (map, outcome) => activeFrame()?.recordMap?.(map, outcome),
    beforePreview
  };

  async function save(choice) {
    buttons.forEach(button => button.disabled = true);
    const revision = withdrawals;
    const previousExpiry = optOutExpiry();
    if (choice === "no") {
      try {
        localStorage.setItem(optOutKey, String(Date.now() + 365 * 86400000));
      } catch { /* BroadcastChannel and the preference cookie still work. */ }
      apply("do_not_track");
      channel?.postMessage("do_not_track");
    }
    try {
      const result = await fetch("/api/v1/consent", {
        method: "POST",
        keepalive: true,
        body: new URLSearchParams({ consent: choice })
      });
      if (!result.ok) throw Error();
      // Check storage too, in case the other tab's message hasn't arrived yet.
      if (choice === "yes" && revision === withdrawals && previousExpiry === optOutExpiry()) {
        try { localStorage.removeItem(optOutKey); } catch { /* Storage unavailable. */ }
        apply("track");
        channel?.postMessage("track");
      }
    } catch {
      if (banner) banner.hidden = false;
      if (status) status.textContent = choice === "no"
        ? "Analytics stopped. We couldn’t save your opt-out on the server. Please try again."
        : "We couldn’t save your preference. Please try again.";
    } finally {
      buttons.forEach(button => button.disabled = false);
    }
  }

  buttons.forEach(button => button.addEventListener("click", () => save(button.dataset.consent)));
  channel?.addEventListener("message", event => apply(event.data));
  window.addEventListener("storage", event => {
    if (event.key === optOutKey && event.newValue !== null) apply("do_not_track");
  });
  window.addEventListener("pageshow", event => {
    if (!event.persisted) return;
    // Let the frame flush consented events on pagehide. On return, recheck
    // the local opt-out and require fresh server consent before measuring.
    closeFrame();
    apply(preference);
  });
  apply(preference);
})();
