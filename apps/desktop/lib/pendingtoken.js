// 5d: the CREATE-time "pending generated token" slot, held in the MAIN process so
// the token NEVER crosses to the renderer. The Create modal has no projectId yet,
// so a generated token is parked here and sealed onto the project add-project mints.
//
// A single slot is sufficient: create is modal + serial. The token is MEMORY-ONLY
// and NEVER logged. An abandoned generate self-expires via a TTL so it can't seal
// into an unrelated later create. Pure (no Electron) so it's unit-testable.
class PendingTokenSlot {
  constructor({ ttlMs = 10 * 60 * 1000, now = Date.now } = {}) {
    this._ttlMs = ttlMs;
    this._now = now;
    this._slot = null;        // { token, at } | null
    this._timer = null;       // TTL timer handle
  }

  // Park a captured token. Resets the TTL timer. Replaces any prior token.
  set(token) {
    this._slot = { token, at: this._now() };
    if (this._timer) clearTimeout(this._timer);
    this._timer = setTimeout(() => this.clear(), this._ttlMs);
    if (this._timer && this._timer.unref) this._timer.unref();
  }

  // Drop the token + cancel the TTL timer. Idempotent.
  clear() {
    this._slot = null;
    if (this._timer) { clearTimeout(this._timer); this._timer = null; }
  }

  // True if a non-expired token is parked.
  has() {
    if (!this._slot) return false;
    return this._now() - this._slot.at <= this._ttlMs;
  }

  // Consume the token IFF still fresh; ALWAYS clears the slot. Returns the token or
  // null (empty / expired). This is the single consumption point used by add-project.
  take() {
    const s = this._slot;
    const fresh = !!s && (this._now() - s.at <= this._ttlMs);
    this.clear();
    return fresh ? s.token : null;
  }
}

module.exports = { PendingTokenSlot };
