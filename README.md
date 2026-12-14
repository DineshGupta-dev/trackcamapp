# TrackVision Sync

Multi-camera recording and timestamp alignment for TrackVision AI.

## 1. Instructions for Codex

Build a working local-first application in this repository. Treat this README as the implementation specification. Implement one milestone at a time, run tests, and update a progress checklist. Do not substitute simulated synchronization for real capture. Do not report a feature as complete until tested. Preserve existing working code. Ask before changing architecture or adding paid dependencies.

## 2. Objective and scope

A Windows laptop hosts a controller dashboard; Android/iOS phones join through a browser over the same LAN. Start with two phones, then validate five; allow selection of 1–10 cameras (10 is a configurable limit, not a proven capacity). No cloud, paid API, account, or internet dependency at runtime after installation. Record consenting participants only. The application collects datasets; person detection, ReID, tracking, and floor-plan projection belong to TrackVision AI, not this recorder.

Software synchronization is not hardware genlock. Browser camera timestamps may represent delivery rather than exposure, and variable frame rates, rolling shutter, and encoder delays remain. Never claim exact simultaneous exposure. Target measured alignment within one 30 FPS frame (33.3 ms) at the 95th percentile in controlled tests; mark sessions failing or lacking evidence as unverified/failed. A native Android capture client with sensor timestamps or hardware-triggered cameras may be needed if browser capture cannot meet this target.

## 3. Stack

- Python 3.11+, FastAPI, Uvicorn, WebSocket control, SQLite for session state.
- HTML/CSS/TypeScript with Vite; simple responsive dashboard and mobile capture page.
- getUserMedia for camera access; MediaRecorder for local video chunks; IndexedDB for temporary durable storage (subject to browser quota/eviction).
- Feature-detect requestVideoFrameCallback for preview timing diagnostics; WebCodecs/MediaStreamTrackProcessor only as an optional enhanced capture path after compatibility testing. Do not equate preview callbacks with encoded frame timestamps.
- FFmpeg and ffprobe for media inspection, timestamp extraction, alignment and export. Install locally and check binaries at startup.
- pytest, Playwright for automated UI/control tests; real phones for camera and timing acceptance.
- HTTPS/WSS required for phone camera access on LAN. Use a locally trusted development certificate with LAN hostname/IP SAN, e.g. mkcert; install only its public CA certificate on participating devices with consent. Never distribute the CA private key. Document Android/iOS trust steps and firewall configuration. Do not expose the server to the public internet.

## 4. Architecture

```mermaid
flowchart TD
 A[Controller dashboard] --> B[FastAPI session coordinator]
 B <-->|WSS control and clock probes| C[Phone camera clients 1 to N]
 C --> D[Local recording and chunk storage]
 D -->|Resumable HTTPS upload| E[Session storage]
 E --> F[ffprobe and synchronization pipeline]
 F --> G[Aligned MP4 and timestamp metadata]
 G --> H[TrackVision AI]
```

Capture locally rather than relying on live streaming for the master recording. Optional preview uses throttled JPEG snapshots (1–2 FPS), disabled during capture by default to reduce load. No audio by default; optional audio only with consent.

## 5. User workflow and screens

1. Create session: name, camera count (1–10), requested resolution (720p default, 1080p optional), FPS (30 default), duration limit, optional floor-plan image.
2. Display one QR join URL with expiring session token; camera clients select/receive a unique slot CAM_01 … CAM_N. Controller approves devices and can rename slots.
3. Camera client requests permission, chooses rear/front camera, shows preview, actual negotiated settings, free-storage estimate where supported, and sync status. Keep the page foregrounded and screen awake where supported; warn against locking/backgrounding.
4. Dashboard shows connected/ready/recording/uploading/error, RTT, estimated clock uncertainty, actual settings, last heartbeat and per-camera notes/location. Start enabled only when every selected camera is ready, unless operator explicitly chooses a partial session.
5. Start synchronized recording; show countdown, elapsed time, stop button, and camera status. Use common future start/stop deadlines, not immediate broadcast commands.
6. Record a common visible flash or other shared timing reference near beginning and end wherever practical; if cameras cannot see a common reference, use a validated shared time-reference device or overlapping-camera calibration procedure. Mark verification unavailable if none exists.
7. Stop, upload, validate, align, preview videos side by side with a shared scrubber, show report and export. Allow retry of failed uploads and preserve raw files.

## 6. Mandatory synchronization design

### 6.1 Common clock

Use server monotonic time (Python time.monotonic_ns) as session reference, converted to milliseconds relative to session origin; store UTC separately for display. Use performance.now() on each browser. Do not use Date.now() for elapsed time. For each probe record client send c0, server receive s1, server send s2, client receive c3, all in milliseconds on their respective monotonic clocks.

```
offset = ((s1-c0)+(s2-c3))/2
rtt = (c3-c0)-(s2-s1)
server_time_estimate = client_time + offset
```

Collect 20 probes before arming; reject invalid/high-delay samples, use median offset of the lowest-RTT subset (e.g. 5), and retain all samples. RTT/2 is a network uncertainty indicator, not a guaranteed error bound. Repeat probes every 5 seconds during capture; fit a robust affine mapping server_time = a * client_time + b when enough samples span the session. Report drift in ppm and residuals. Fall back to offset-only mapping when fit is unstable. Flag reconnects, page reloads, and clock discontinuities; never silently join incompatible clock epochs.

### 6.2 Scheduled capture

Warm camera streams before arming. Server chooses T0 at least 5 seconds in the future, sends ARM with session ID, command ID and T0, waits for all ACKs before a deadline, and cancels/reschedules if any required client is not ready. Clients translate T0 to their local monotonic clock and schedule recording with a short pre-roll (e.g. 2 seconds). Capture actual recorder start event and first available media timing; log command receipt and callback delays. A timer firing is not proof of first exposure. Start/stop commands must be idempotent. Use scheduled T1 with a post-roll (e.g. 1 second). If disconnected during recording, continue local capture until scheduled duration limit or local emergency stop. Never discard successful recordings because another camera fails.

### 6.3 Media timing and alignment

- Store original MIME/container, actual dimensions, codec, nominal FPS, recorder events, chunk sequence and monotonic timestamps. Choose MIME with MediaRecorder.isTypeSupported; do not assume all phones produce MP4.
- Preserve media PTS and time base via ffprobe. MediaRecorder chunk times and preview callbacks are diagnostics, not a guaranteed mapping from encoded frames to capture times. For browser MVP, estimate media origin from recorder events and refine/validate with recorded reference events. Label this estimated timing. Enhanced capture may use timestamped source frames and explicitly preserve the mapping to encoded PTS.
- For each camera map media PTS to common session time using estimated origin and drift; refine with beginning/end reference events when available. Store mapping method, confidence and residuals. Do not infer missing timestamps from nominal FPS alone.
- Find common usable interval: maximum of requested T0 and all valid first-frame times, minimum of requested T1 and all valid last-frame times. Reject empty overlap. Generate common 30 FPS timeline using integer frame indices and rational time base. Select nearest source frame for each target time with configurable tolerance (default 33.3 ms); log missing, repeated and dropped frames. If outside tolerance, mark invalid and use a visibly blank placeholder in aligned output, never fabricate an observation. Keep frame validity CSV for downstream tracking.
- Decode and re-encode aligned videos to H.264 MP4/yuv420p with identical frame count, start PTS zero and output FPS. Use FFmpeg for encoding; implement explicit frame selection or verify filter-based mapping against exported frame indices. Do not use stream-copy trimming as proof of frame alignment.
- Preserve originals. Export per-camera source PTS, estimated common time, target time, delta, source index and validity. Validate output with ffprobe and shared physical timing references. Identical output duration alone is not synchronization.

## 7. Control protocol and APIs

REST: POST /api/sessions; GET /api/sessions/{id}; POST /api/sessions/{id}/arm; POST /api/sessions/{id}/stop; POST /api/sessions/{id}/finalize; GET /api/sessions/{id}/report; GET /api/sessions/{id}/export; PUT /api/sessions/{id}/cameras/{camera_id}/chunks/{seq}; POST /api/sessions/{id}/cameras/{camera_id}/complete.

WebSocket /ws/session/{id}: JOIN, READY, SYNC_PROBE, SYNC_REPLY, ARM, ARM_ACK, CANCEL, RECORDING_STARTED, HEARTBEAT, STOP_AT, RECORDING_STOPPED, ERROR, STATUS. Include protocol version, session ID, camera ID, command ID where applicable and typed payload. Validate schemas and authorization. Controller token distinct from camera token. Heartbeat every 2 seconds; mark stale after 6 seconds without assuming capture stopped.

Session states: CREATED → WAITING → READY → ARMED → RECORDING → STOPPING → UPLOADING → PROCESSING → COMPLETE or PARTIAL/FAILED. Camera states tracked independently. Persist transitions; recover interrupted sessions without inventing successful completion.

## 8. Storage and reliability

MediaRecorder emits ordered chunks (request roughly 1-second timeslice; actual timing may vary). Persist chunks locally, upload with sequence number, byte count and SHA-256, retry with backoff, deduplicate by camera/session/sequence. Reassemble exact original byte sequence; chunks may not be independently playable. Verify final sequence manifest and probe file before marking complete. Keep local chunks until server confirms integrity; allow manual cleanup. Monitor storage and stop safely if quota exhausted. Stream uploads to disk; enforce size limits, sanitize IDs, prevent path traversal, use atomic writes and avoid loading full video into RAM. No silent deletion. Estimate 5 cameras × 4 Mbps × 10 min ≈ 1.5 GB raw, plus aligned outputs and temporary files. Actual bitrate varies.

## 9. Dataset contract

```
recordings/<session_id>/
  session.json
  floorplan.png                 # optional
  raw/CAM_01.<actual_extension>
  raw/CAM_02.<actual_extension>
  aligned/CAM_01.mp4
  aligned/CAM_02.mp4
  metadata/CAM_01_frames.csv
  metadata/CAM_02_frames.csv
  metadata/clock_samples.jsonl
  metadata/events.jsonl
  sync_report.json
```

session.json: schema_version, session_id, created_utc, requested_camera_count, actual_camera_count, requested_fps, output_fps, common_start_ms, common_end_ms, frame_count, camera IDs, actual capture settings, file paths, optional floor-plan coordinates and calibration references (do not invent calibration), verification status.

CSV columns: output_frame_index,target_session_ms,source_frame_index,source_pts_ms,estimated_source_session_ms,delta_ms,valid,repeated,timing_method. Use zero-based frame indices; missing values empty. sync_report.json includes per-camera offset, RTT distribution, drift, estimated alignment residuals, physical-reference residuals when available, invalid/repeated frames, common duration, warnings and status VERIFIED/PARTIAL/UNVERIFIED/FAILED. Export ZIP without changing original files. Downstream TrackVision AI reads aligned videos at matching frame indices and skips invalid observations.

## 10. Repository structure

```
backend/app/{main,api,models,session,clock,storage,alignment,report}.py
frontend/src/{controller,camera,clock,recorder,upload,review}.ts
frontend/index.html
frontend/camera.html
tests/{unit,integration,e2e}/
scripts/{setup.ps1,run.ps1,check_environment.py}
recordings/                    # gitignored
certs/                         # gitignored; no private keys committed
.env.example
.gitignore
README.md
```

Provide pinned dependencies, configuration for host/port/storage, a Windows setup script, and a run script. Default bind localhost; explicit LAN mode binds 0.0.0.0 with HTTPS, token checks and firewall guidance. Never disable browser security to bypass camera permissions.

## 11. Implementation milestones

- [ ] M1: Scaffold backend/frontend, HTTPS setup, session creation, QR joining, camera count and permission/preview on two real phones.
- [ ] M2: Clock probes, heartbeat, readiness, scheduled ARM/STOP, local capture, event logging; test two real phones.
- [ ] M3: IndexedDB chunks, resumable upload, integrity validation, failure handling, raw video playback.
- [ ] M4: PTS extraction, estimated clock/media mapping, common interval, aligned MP4/CSV, report; synthetic timing fixtures and physical-reference tests.
- [ ] M5: Review screen, ZIP export, five-camera LAN stress test, documentation. Validate 10 separately before claiming support.

Estimated 5–10 focused development days for a basic browser MVP with Codex assistance; device compatibility and reliable measured synchronization may take longer. Prioritize two-camera correctness over dashboard polish.

## 12. Acceptance tests (mandatory)

- Camera count 1, 2, 5; duplicate slot rejection; permissions denied; unsupported MIME; device disconnect before arm; missing ACK cancellation.
- Synthetic clock offsets/drift/asymmetric latency; ensure high uncertainty is reported, not hidden. Test duplicate commands and reconnects.
- Record 60 seconds and 10 minutes with two phones, then five. Use a common visible timing reference at multiple points including start/end; compare event frame times after alignment. Target p95 pairwise absolute residual ≤33.3 ms on measured events, report max and sample count. This is an empirical target, not a guarantee for unobserved frames. If only a few reference events exist, report individual residuals rather than a misleading percentile.
- Verify aligned files share FPS, frame count and duration; verify CSV source mappings and invalid placeholders. Test variable FPS, missing frames, unequal start/stop times and corrupt inputs.
- Disconnect Wi-Fi during recording; verify local capture continues where supported, reconnect and retry upload. Test interrupted uploads, storage limits, background/lock behavior and partial export.
- Run unit/integration tests and real-device checklist; document device/browser versions and observed timing results. Never mark simulated tests as real-device validation.

## 13. First Codex task

Read this README and inspect the repository. Create an implementation plan and implement M1 only. Build a functional FastAPI backend and responsive controller/camera pages, configurable camera count, unique slots, QR joining, HTTPS setup and camera preview. Add tests, Windows setup/run scripts and clear instructions for testing on two physical phones. Run available automated tests and report actual results, limitations and next steps. Do not claim synchronization is implemented until M2–M4 and real-device validation are complete. Continue with subsequent milestones only after reviewing M1.

## M1 implementation plan and progress

- [x] Scaffold FastAPI, SQLite, Vite pages, configuration and Windows scripts.
- [x] Implement session creation, expiring QR join links, unique camera slots, camera preview and dashboard status.
- [ ] Run automated tests and validate the complete flow on two physical phones; M1 remains open until this succeeds.
- [ ] M2�M5 remain unimplemented and require review before starting.

### Local setup and two-phone test

Install Python 3.11 or later, Node.js and npm. In PowerShell from this repository, run `powershell -ExecutionPolicy Bypass -File scripts/setup.ps1`. For a desktop-only smoke test, run `powershell -ExecutionPolicy Bypass -File scripts/run.ps1` and open `http://127.0.0.1:8000`. Phone camera access requires trusted HTTPS; localhost HTTP is not usable from phones. Run tests with `.\.venv\Scripts\python.exe -m pytest`.

For LAN testing, install mkcert locally, identify the laptop's LAN IP with `ipconfig`, and make a certificate with that IP in the SAN: `mkcert -install`, then `mkdir certs` and `mkcert -cert-file certs/lan.pem -key-file certs/lan-key.pem <LAN-IP> localhost 127.0.0.1`. Follow mkcert's platform instructions to install **only the public root CA certificate** (`mkcert -CAROOT`, file `rootCA.pem`) on each consenting phone. On iOS install its configuration profile and enable full trust in Settings > General > About > Certificate Trust Settings; on Android install the CA certificate through security settings (menus vary by version). Never distribute `rootCA-key.pem` or the server private key. Remove the trust after testing if appropriate.

Run `powershell -ExecutionPolicy Bypass -File scripts/run.ps1 -Lan`, open `https://<LAN-IP>:8000` on the laptop, and create a two-camera session. Connect both phones to the same private LAN, scan the QR with each, select different slots, grant camera permission, and verify both previews, negotiated settings and dashboard statuses. Try rejecting permission and selecting an occupied slot. Keep the pages foregrounded. Record phone model, OS, browser and results; no real-device validation has been performed here. The link expires after one hour; occupied slots persist for the session, and a page reload currently requires creating a new session. Protect the join URL as a credential. M1 does not provide controller approval or reclaiming slots.

Allow inbound TCP port 8000 only on the Windows Private network profile if the firewall blocks phones; do not expose the service to the public internet. LAN mode requires the certificate and binds all interfaces. Install FFmpeg and ffprobe locally for later milestones; `python scripts/check_environment.py` checks availability. The frontend needs a build after changes (`cd frontend; npm.cmd run build`). The server stores session state in `recordings/sessions.db`; set `DATABASE` to change it. Video recording, synchronization, uploads, alignment and verification are not implemented.
