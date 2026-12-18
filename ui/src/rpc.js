// Thin bridge to the Rust sidecar command. The webview has no shell/fs/process
// permissions: every host action is a single `rpc(method, params)` Tauri command,
// which the Rust side forwards to `python3 -m bulkhead rpc` over JSON-lines.
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

export function rpc(method, params = {}) {
  return invoke("rpc", { method, params });
}

// Sidecar stdout events (log lines, crash/restart notices) are emitted by Rust
// as `bulkhead-event`; resolve an unsubscribe handle.
export function onEvent(handler) {
  let unlisten = null;
  listen("bulkhead-event", (e) => handler(e.payload))
    .then((u) => { unlisten = u; })
    .catch(() => { /* not running under Tauri (plain browser/vite) */ });
  return () => { try { unlisten && unlisten(); } catch { /* noop */ } };
}

export function isTauri() {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}
