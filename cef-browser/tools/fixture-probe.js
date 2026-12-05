// Local fixture only. A new token supersedes a pending request. Returning a
// double-rAF marker estimates renderer scheduling, not compositor present.
(() => {
  let pending = null;
  function arm() {
    const ticket = pending;
    if (!ticket || ticket.armed || document.visibilityState !== "visible") return;
    ticket.armed = true;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      if (pending !== ticket) return;
      ticket.armed = false;
      if (document.visibilityState !== "visible") return;
      pending = null;
      document.title = "HWIGOAT_FIXTURE_FRAME:" + ticket.id + ":" +
        (document.pictureInPictureElement ? "1" : "0");
    }));
  }
  window.hwigoatFixtureProbe = id => {
    if (!Number.isSafeInteger(id) || id <= 0) return;
    pending = {id, armed: false};
    arm();
  };
  document.addEventListener("visibilitychange", arm);
})();
