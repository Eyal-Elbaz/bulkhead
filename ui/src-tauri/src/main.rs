//! Bulkhead Tauri shell. The webview only gets the single `rpc` command;
//! all child-process ownership lives in the supervised `sidecar` module.

mod sidecar;

use std::sync::Arc;

use sidecar::{supervise, Sidecar};
use tauri::{RunEvent, State};
use serde_json::Value;

#[tauri::command]
fn rpc(
    sidecar: State<'_, Arc<Sidecar>>,
    method: String,
    params: Option<Value>,
) -> Result<Value, String> {
    // Tauri runs non-async commands on its blocking command pool, so the
    // bounded recv_timeout inside request() does not stall the UI thread.
    sidecar.request(&method, params.unwrap_or_else(|| serde_json::json!({})))
}

fn main() {
    let sidecar = Sidecar::new();
    let setup_arc = sidecar.clone();
    let run_arc = sidecar.clone();

    tauri::Builder::default()
        .manage(sidecar)
        .invoke_handler(tauri::generate_handler![rpc])
        .setup(move |app| {
            let handle = app.handle().clone();
            std::thread::spawn(move || supervise(setup_arc, handle));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building the Bulkhead Tauri application")
        .run(move |_app, event| {
            // Ensure no orphan `python3 -m bulkhead rpc` child survives the GUI.
            if let RunEvent::ExitRequested { .. } = event {
                run_arc.kill_child();
            }
        });
}
