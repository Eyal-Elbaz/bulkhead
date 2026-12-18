# Proxy / TLS Interception Spike (Android 35 `wa-lab`)

Date: 2026-12-18. AVD `wa-lab` (`system-images;android-35;google_apis;x86_64`, userdebug, `adb root`).
Raw log: [`../logs/proxy-tls-spike.log`](../logs/proxy-tls-spike.log).

## Summary

| Mechanism | Status | Evidence / Limitation |
| --- | --- | --- |
| Per-UID `iptables -t nat` DNAT to `10.0.2.2:<port>` | **VERIFIED** (transport) | 84 packets / 5040 bytes of user-12 Chrome `:443` traffic hit host `127.0.0.1:18080` with TLS ClientHello bytes. QEMU SLIRP NAT drops `SO_ORIGINAL_DST` on the host, so host proxy must use SNI / `Host:` header (Burp invisible / mitmproxy) or WireGuard/TUN. |
| Android 35 Conscrypt APEX CA injection (`/apex/com.android.conscrypt/cacerts`) | **VERIFIED** (tmpfs + `nsenter`) | Root-namespace `tmpfs` mount (`146` certs) did **not** propagate to `zygote64` (`145` certs). `/system/bin/nsenter --mount=/proc/383/ns/mnt` succeeded (`rc=0`) and `zygote64` saw `146` certs. Already-running processes (`system_server`, warm apps) keep old mount namespaces unless also `nsenter`ed or restarted. |
| Host proxy (`mitmproxy` / `burpsuite`) e2e TLS decrypt | **NOT RUN** (absent on host) | Neither `mitmproxy`/`mitmdump` nor `burpsuite` is installed on the host. |
| Fail-closed `proxy` / `burp` / `mitmproxy` profiles in `bulkhead run` | **KEPT REFUSED** | Per fail-closed policy, profiles remain refused until full end-to-end proxy + CA enforcement is integrated and verified. |

## Cleanup

- Removed `bh_nat` chain and `OUTPUT -j bh_nat` jump.
- Stopped and removed temporary container `bh-proxyspike` (user `12`).
- Unmounted test `tmpfs` from `/apex/com.android.conscrypt/cacerts` in both root and `zygote64` namespaces (`145` certs restored) and deleted `/data/local/tmp/bh_cacerts`.
