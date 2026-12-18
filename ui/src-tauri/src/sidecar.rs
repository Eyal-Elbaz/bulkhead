//! Supervised `bulkhead rpc` JSON-lines sidecar.
//!
//! The webview never spawns processes: all child-process ownership lives here
//! in Rust. A supervisor thread owns the child, routes stdout responses to the
//! pending Tauri command by request id, forwards server notifications to the
//! webview as `bulkhead-event`, restarts with exponential backoff on crash, and
//! kills the child when the app exits without respawning.

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{mpsc::channel, mpsc::Sender, Arc, Mutex};
use std::thread;
use std::time::Duration;

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};

type RpcResult = Result<Value, String>;
type PendingMap = HashMap<u64, Sender<RpcResult>>;

#[derive(Debug, Clone, PartialEq, Eq)]
enum LaunchTarget {
    #[cfg(debug_assertions)]
    Module { root: PathBuf },
    Zipapp { pyz: PathBuf },
}

pub struct Sidecar {
    interpreter: String,
    stdin: Mutex<Option<ChildStdin>>,
    child: Mutex<Option<Child>>,
    pending: Mutex<PendingMap>,
    next_id: AtomicU64,
    shutdown: AtomicBool,
}

impl Sidecar {
    pub fn new() -> Arc<Self> {
        Arc::new(Self {
            interpreter: std::env::var("BULKHEAD_PYTHON").unwrap_or_else(|_| "python3".to_string()),
            stdin: Mutex::new(None),
            child: Mutex::new(None),
            pending: Mutex::new(HashMap::new()),
            next_id: AtomicU64::new(1),
            shutdown: AtomicBool::new(false),
        })
    }

    /// Send one JSON-lines request and block (on a Tauri blocking command thread)
    /// until the matching response id arrives or the 120s timeout/exit fires.
    pub fn request(&self, method: &str, params: Value) -> RpcResult {
        if self.shutdown.load(Ordering::SeqCst) {
            return Err("bulkhead rpc sidecar is shutting down".to_string());
        }
        let id = self.next_id.fetch_add(1, Ordering::SeqCst);
        let (tx, rx) = channel::<RpcResult>();
        self.pending.lock().unwrap().insert(id, tx);

        let line = json!({"id": id, "method": method, "params": params}).to_string();
        let wrote = {
            let mut guard = self.stdin.lock().unwrap();
            match guard.as_mut() {
                Some(stdin) => {
                    let r = writeln!(stdin, "{line}").and_then(|_| stdin.flush());
                    r.is_ok()
                }
                None => false,
            }
        };

        if !wrote {
            self.pending.lock().unwrap().remove(&id);
            return Err("bulkhead rpc sidecar is not running".to_string());
        }

        match rx.recv_timeout(Duration::from_secs(120)) {
            Ok(res) => res,
            Err(_) => {
                self.pending.lock().unwrap().remove(&id);
                Err(format!(
                    "operation '{method}' timed out after 120s; check adb/emulator status or logs"
                ))
            }
        }
    }

    fn fail_pending(&self, reason: &str) {
        let mut pending = self.pending.lock().unwrap();
        for (_, tx) in pending.drain() {
            let _ = tx.send(Err(reason.to_string()));
        }
    }

    /// Terminate the supervised child and prevent supervisor respawn on exit.
    pub fn kill_child(&self) {
        self.shutdown.store(true, Ordering::SeqCst);
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
        *self.stdin.lock().unwrap() = None;
        self.fail_pending("application shutting down");
    }
}

/// Resolve how to launch `bulkhead rpc`.
/// In release builds, always run the bundled `bulkhead.pyz` from `resource_dir` (or `BULKHEAD_PYZ`).
/// In debug builds, prefer `BULKHEAD_ROOT` or the repo's `bulkhead/` package, falling back to `bulkhead.pyz`.
fn resolve_launch(resource_dir: Option<&Path>) -> Result<LaunchTarget, String> {
    if let Ok(pyz) = std::env::var("BULKHEAD_PYZ") {
        let p = PathBuf::from(pyz);
        if p.is_file() {
            return Ok(LaunchTarget::Zipapp { pyz: p });
        }
    }

    #[cfg(debug_assertions)]
    {
        if let Ok(r) = std::env::var("BULKHEAD_ROOT") {
            let p = PathBuf::from(r);
            if p.join("bulkhead").is_dir() {
                return Ok(LaunchTarget::Module { root: p });
            }
        }
        let dev = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
        if dev.join("bulkhead").is_dir() {
            if let Ok(c) = dev.canonicalize() {
                return Ok(LaunchTarget::Module { root: c });
            }
        }
    }

    if let Some(dir) = resource_dir {
        let pyz = dir.join("bulkhead.pyz");
        if pyz.is_file() {
            return Ok(LaunchTarget::Zipapp { pyz });
        }
    }

    Err("bundled bulkhead.pyz resource not found in resource_dir".to_string())
}

fn spawn_child(
    interpreter: &str,
    target: &LaunchTarget,
) -> std::io::Result<(Child, ChildStdin, ChildStdout)> {
    let mut cmd = Command::new(interpreter);
    match target {
        #[cfg(debug_assertions)]
        LaunchTarget::Module { root } => {
            cmd.args(["-m", "bulkhead", "rpc"])
                .current_dir(root)
                .env("PYTHONPATH", root);
        }
        LaunchTarget::Zipapp { pyz } => {
            cmd.arg(pyz).arg("rpc");
        }
    }
    cmd.env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit()); // python logs go to the Tauri/cargo console, never the JSON stdout
    let mut child = cmd.spawn()?;
    let stdin = child
        .stdin
        .take()
        .ok_or_else(|| std::io::Error::new(std::io::ErrorKind::Other, "child stdin unavailable"))?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| std::io::Error::new(std::io::ErrorKind::Other, "child stdout unavailable"))?;
    Ok((child, stdin, stdout))
}

fn handle_line(sidecar: &Sidecar, app: &AppHandle, line: &str) {
    let Ok(v) = serde_json::from_str::<Value>(line) else { return };

    // Responses carry the request id; server notifications do not.
    let id = v
        .get("id")
        .and_then(|i| i.as_u64())
        .or_else(|| v.get("id").and_then(|i| i.as_str()).and_then(|s| s.parse().ok()));

    if let Some(id) = id {
        if let Some(tx) = sidecar.pending.lock().unwrap().remove(&id) {
            let result = if let Some(err) = v.get("error") {
                let msg = err
                    .get("message")
                    .and_then(|m| m.as_str())
                    .unwrap_or("bulkhead rpc error")
                    .to_string();
                Err(msg)
            } else {
                Ok(v.get("result").cloned().unwrap_or(Value::Null))
            };
            let _ = tx.send(result);
        }
    } else {
        let _ = app.emit("bulkhead-event", v.clone());
    }
}

/// Supervisor: keep the rpc child alive with exponential backoff until `shutdown` is set.
pub fn supervise(sidecar: Arc<Sidecar>, app: AppHandle, resource_dir: Option<PathBuf>) {
    let mut backoff = Duration::from_millis(500);
    while !sidecar.shutdown.load(Ordering::SeqCst) {
        let target = match resolve_launch(resource_dir.as_deref()) {
            Ok(t) => t,
            Err(e) => {
                let _ = app.emit(
                    "bulkhead-event",
                    json!({"line": format!("sidecar config error: {e}"), "cls": "err"}),
                );
                thread::sleep(backoff);
                backoff = (backoff * 2).min(Duration::from_secs(10));
                continue;
            }
        };

        match spawn_child(&sidecar.interpreter, &target) {
            Ok((child, stdin, stdout)) => {
                *sidecar.stdin.lock().unwrap() = Some(stdin);
                *sidecar.child.lock().unwrap() = Some(child);
                backoff = Duration::from_millis(500);

                let reader = BufReader::new(stdout);
                for res in reader.lines() {
                    match res {
                        Ok(l) if !l.trim().is_empty() => handle_line(&sidecar, &app, &l),
                        Ok(_) => {}
                        Err(_) => break,
                    }
                }

                // stdout EOF means the child exited.
                if let Ok(mut g) = sidecar.child.lock() {
                    if let Some(c) = g.as_mut() {
                        let _ = c.wait();
                    }
                    *g = None;
                }
                *sidecar.stdin.lock().unwrap() = None;
                if sidecar.shutdown.load(Ordering::SeqCst) {
                    break;
                }
                sidecar.fail_pending("bulkhead rpc sidecar exited; restarting");
                let _ = app.emit(
                    "bulkhead-event",
                    json!({"line": "sidecar exited; restarting…", "cls": "err"}),
                );
            }
            Err(e) => {
                if sidecar.shutdown.load(Ordering::SeqCst) {
                    break;
                }
                let _ = app.emit(
                    "bulkhead-event",
                    json!({"line": format!("sidecar spawn failed: {e}; retrying"), "cls": "err"}),
                );
            }
        }
        if sidecar.shutdown.load(Ordering::SeqCst) {
            break;
        }
        thread::sleep(backoff);
        backoff = (backoff * 2).min(Duration::from_secs(10));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn kill_child_sets_shutdown_and_blocks_requests() {
        let s = Sidecar::new();
        assert!(!s.shutdown.load(Ordering::SeqCst));
        s.kill_child();
        assert!(s.shutdown.load(Ordering::SeqCst));
        let err = s.request("ps", json!({})).unwrap_err();
        assert!(err.contains("shutting down"));
    }

    #[test]
    fn resolve_launch_finds_pyz_in_resource_dir() {
        let dir = std::env::temp_dir().join("bulkhead_res_test");
        let _ = std::fs::create_dir_all(&dir);
        let pyz = dir.join("bulkhead.pyz");
        std::fs::write(&pyz, b"#!/usr/bin/env python3\n").unwrap();
        // In release builds (or when dev dir isn't used), resource_dir/bulkhead.pyz is resolved.
        let res = resolve_launch(Some(&dir));
        assert!(res.is_ok());
        let _ = std::fs::remove_file(&pyz);
        let _ = std::fs::remove_dir(&dir);
    }
}
