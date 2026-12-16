/*
 * A tab with an unsaved form is never a cleanup candidate. We cannot read the
 * page's private state, so the conservative signal is simple: any input,
 * paste, or change marks this tab protected until it navigates. That may keep
 * a tab longer than necessary, which is the right trade for a tab thief.
 */
(() => {
  const api = typeof browser !== "undefined" ? browser : chrome;
  let dirty = false;

  function markDirty() {
    if (dirty) return;
    dirty = true;
    try {
      api.runtime.sendMessage({ type: "dirty", dirty: true }).catch(() => {});
    } catch (_) {
      // The extension was reloaded or removed; there is nobody to tell.
    }
  }

  document.addEventListener("input", markDirty, true);
  document.addEventListener("change", markDirty, true);
  document.addEventListener("paste", markDirty, true);
})();
