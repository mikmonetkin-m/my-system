---
name: home-network-device-identification
description: "Use when identifying devices by Wi-Fi off/on tests."
---
# Identify a home device without changing router settings

1. Discover existing authorised router access through the shared task console before asking the owner for screenshots or new passwords. Never print credentials. Михаил's existing project is `/root/Claude/kontrol-noutbuka`, with `keenetic.py` and an existing `.env`; intercom work is `/root/Claude/домашние-камеры`. Inspect current files before reuse.
2. Restrict actions to router reads. Do not change ports, block devices, scan unrelated networks, reset hardware, or send door/relay commands. A LAN IP in a router listing is not automatically reachable from a remote server.
3. Save private before/off/on snapshots keyed by full MAC. Let the owner perform the device Wi-Fi toggle; do not cut lock power. Distinguish Wi-Fi off from screen standby and await confirmation. Preserve each stage and timestamps.
4. Compare IP, active, link and hostname, not merely online counts. In the actual setup, an entry retained active=true/link=up while its IP changed to 0.0.0.0. An online-flag-only test misses this evidence.
5. An unrelated client can appear during the off stage. Do not call it the target. Require the same MAC's address loss/disconnection and return correlated with the owner's off/on actions.
6. Repeat the read after a short bounded settling interval. In the observed test the first on snapshot still had no address; a read after 15 seconds showed restoration. If correlation is missing, report uncertainty and clarify the toggle rather than inventing identification or a cause.
7. Register evidence on the existing console task and read back the exact target. Finding IP/MAC is not proof of exact model, RTSP/ONVIF, call events, talk, unlock support or the cause of latency. Keep the overall integration task open.

## Working Procedure (Keenetic via kontrol-noutbuka)

- Load the existing router client: `sys.path.insert(0, '/root/Claude/kontrol-noutbuka'); from keenetic import Keenetic`
- Read credentials from existing `.env` (never print them)
- Call `router.hosts()` to get full client list with MAC, IP, active, link, hostname, interface
- Save baseline snapshot (before), then after owner toggles device Wi-Fi off (off), then after toggle on (on)
- Compare all three stages by full MAC; look for IP disappearance (to 0.0.0.0) and return, not just active/link changes
- The PS-Link PS-736DP was identified at `192.168.1.72` via MAC suffix `ff:ff:67` showing IP 192.168.1.72 → 0.0.0.0 → 192.168.1.72
- Also check `router.cli('show associations')` for Wi-Fi association state (authenticated, RSSI, uptime)
- Save evidence to `/root/Claude/домашние-камеры/private_snapshots/` and register on pult task

### Probe script used: `/root/Claude/домашние-камеры/probe_hosts.py`

```python
# probe_hosts.py — saves private before/off/on snapshots keyed by full MAC
# Usage: python3 probe_hosts.py before|off|on
# Labels must be exactly 'before', 'off', 'on'
# Reads router.hosts() via Keenetic client from kontrol-noutbuka/.env
# Saves to /root/Claude/домашние-камеры/private_snapshots/{label}.json (chmod 600)
# Compares IP, active, link, hostname; prints DISAPPEARED/APPEARED MACs
```

### Key observations from PS-Link PS-736DP identification:

1. **Router host entries can retain `active=true`/`link=up` while IP changes to `0.0.0.0`** — an online-flag-only predicate misses this evidence. Always compare IP field explicitly.
2. **Unrelated clients may appear during the off stage** — `lwip0` (MAC `60:b1:f8`) appeared when intercom Wi-Fi was off. Do not call it the target. Require same MAC's IP loss AND return.
3. **First `on` snapshot may still show no IP** — after owner said "Включил", the first read still showed `0.0.0.0`; a repeat read after 15 seconds showed restoration. Always repeat after a bounded settling interval.
4. **`show associations` gives Wi-Fi layer visibility** — `router.cli('show associations')` returns authenticated clients with RSSI and uptime, confirming Wi-Fi layer disconnect/reconnect.
5. **Evidence files** — saved in `/root/Claude/домашние-камеры/private_snapshots/`:
   - `before.json`, `off.json`, `on.json` — full host lists with timestamps
   - `off_first.json`, `on_first.json` — first captures at each stage
   - `wifi_associations_off.json` — `show associations` output
   - `identification_candidates.json` — MACs with IP disappearance
   - `ДОМОФОН_ИДЕНТИФИКАЦИЯ.json` — final result registered on pult task `t_b5d7b93dac`

### Device identified:

- **Brand/Model**: PS-Link PS-736DP (wired video intercom, Wi-Fi on monitor)
- **Local IP**: `192.168.1.72`
- **MAC suffix**: `ff:ff:67`
- **Method**: User-controlled Wi-Fi toggle on monitor screen (not power cut)
- **Result registered on pult**: task `t_b5d7b93dac` with file `/root/Claude/домашние-камеры/ДОМОФОН_ИДЕНТИФИКАЦИЯ.json`

### What this does NOT prove:

Finding IP/MAC is not proof of exact model, RTSP/ONVIF, call events, talk, unlock support, or the cause of latency. Keep the overall integration task open. Video, two-way audio, and unlock protocols still need separate verification (separate skill).
