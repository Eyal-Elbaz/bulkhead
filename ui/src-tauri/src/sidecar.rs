//! Supervised `python3 -m bulkhead rpc` JSON-lines sidecar.
//!
//! The webview never spawns processes: all child-process ownership lives here
//! in Rust. A supervisor thread owns the child, routes stdout responses to the
//! pending Tauri command by request id, forwards server notifications to the
//! webview as `bulkhead-event`, restarts with exponential backoff on crash, and
//! kills the child when the app exits.

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{mpsc::channel, mpsc::Sender, Arc, Mutex};
use std::thread;
use std::time::Duration;

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};

type RpcResult = Result<Value, String>;
type PendingMap = HashMap<u64, Sender<RpcResult>>;

pub struct Sidecar {
    interpreter: String,
    root: PathBuf,
    stdin: Mutex<Option<ChildStdin>>,
    child: Mutex<Option<Child>>,
    pending: Mutex<PendingMap>,
    next_id: AtomicU64,
}

impl Sidecar {
    pub fn new() -> Arc<Self> {
        Arc::new(Self {
            interpreter: std::env::var("BULKHEAD_PYTHON").unwrap_or_else(|_| "python3".to_string()),
            root: resolve_root(),
            stdin: Mutex::new(None),
            child: Mutex::new(None),
            pending: Mutex::new(HashMap::new()),
            next_id: AtomicU64::new(1),
        })
    }

    /// Send one JSON-lines request and block (on a Tauri blocking command thread)
    /// until the matching response id arrives or the timeout/exit fires.
    pub fn request(&self, method: &str, params: Value) -> RpcResult {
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
                Err("rpc timed out after 120s".to_string())
            }
        }
    }

    fn fail_pending(&self, reason: &str) {
        let mut pending = self.pending.lock().unwrap();
        for (_, tx) in pending.drain() {
            let _ = tx.send(Err(reason.to_string()));
        }
    }

    /// Terminate the supervised child (used on app exit).
    pub fn kill_child(&self) {
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
        *self.stdin.lock().unwrap() = None;
    }
}

/// Repo root containing the importable `bulkhead/` package.
/// BULKHEAD_ROOT overrides; dev fallback is two levels above src-tauri (CARGO_MANIFEST_DIR).
fn resolve_root() -> PathBuf {
    if let Ok(r) = std::env::var("BULKHEAD_ROOT") {
        let p = PathBuf::from(r);
        if p.join("bulkhead").is_dir() {
            return p;
        }
    }
    let dev = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    if dev.join("bulkhead").is_dir() {
        if let Ok(c) = dev.canonicalize() {
            return c;
        }
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn spawn_child(interpreter: &str, root: &Path) -> std::io::Result<(Child, ChildStdin, ChildStdout)> {
    let mut cmd = Command::new(interpreter);
    cmd.args(["-m", "bulkhead", "rpc"])
        .current_dir(root)
        .env("PYTHONPATH", root)
        .env("PYTHONUNBUFFERED", "1")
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

/// Supervisor: keep the rpc child alive forever, with exponential backoff.
pub fn supervise(sidecar: Arc<Sidecar>, app: AppHandle) {
    let mut backoff = Duration::from_millis(500);
    loop {
        match spawn_child(&sidecar.interpreter, &sidecar.root) {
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
                sidecar.fail_pending("bulkhead rpc sidecar exited; restarting");
                let _ = app.emit(
                    "bulkhead-event",
                    json!({"line": "sidecar exited; restarting…", "cls": "err"}),
                );
            }
            Err(e) => {
                let _ = app.emit(
                    "bulkhead-event",
                    json!({"line": format!("sidecar spawn failed: {e}; retrying"), "cls": "err"}),
                );
            }
        }
        thread::sleep(backoff);
        backoff = (backoff * 2).min(Duration::from_secs(10));
    }
}
