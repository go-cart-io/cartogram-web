(() => {
  const { page } = document.currentScript.dataset;
  let preference = document.currentScript.dataset.preference;
  const status = document.getElementById("cookie-status");
  const buttons = document.querySelectorAll("[data-consent]");
  const banner = document.getElementById("cookie-consent");
  const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel("tracking") : null;
  let frame;

  function stop() {
    if (!frame) return;
    frame.contentDocument?.defaultView?.stopMeasurement?.();
    frame.remove();
    frame = null;
  }

  function apply(choice) {
    preference = choice;
    if (status) {
      status.textContent = choice === "track" ? "You have accepted analytics cookies."
        : choice === "do_not_track" ? "You have opted out of analytics."
        : "You have not chosen yet. Analytics is off.";
    }
    if (choice !== "demand_consent" && banner) banner.hidden = true;
    if (choice !== "track" || !page) {
      stop();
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
    download: (extension) => frame?.contentDocument?.defaultView?.recordDownload?.(extension),
    generation: (map, outcome) => frame?.contentDocument?.defaultView?.recordMap?.(map, outcome)
  };

  async function save(choice) {
    buttons.forEach(button => button.disabled = true);
    if (choice === "no") stop();
    try {
      const result = await fetch("/api/v1/consent", {
        method: "POST",
        body: new URLSearchParams({ consent: choice })
      });
      if (!result.ok) throw Error();
      const saved = choice === "yes" ? "track" : "do_not_track";
      apply(saved);
      channel?.postMessage(saved);
    } catch {
      if (status) status.textContent = "We couldn’t save your preference. Please try again.";
    } finally {
      buttons.forEach(button => button.disabled = false);
    }
  }

  buttons.forEach(button => button.addEventListener("click", () => save(button.dataset.consent)));
  channel?.addEventListener("message", event => apply(event.data));
  window.addEventListener("pagehide", event => {
    if (event.persisted) stop();
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) apply(preference);
  });
  apply(preference);
})();
