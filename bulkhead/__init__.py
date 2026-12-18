"""Bulkhead: per-app/workspace isolation manager for Android emulators.

Host-side, Docker-like orchestration of native Android isolation
(secondary users / managed profiles) over adb. One Python core powers
the CLI and (later) the Tauri GUI. Stdlib only.
"""

__version__ = "0.1.0"
