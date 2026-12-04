# H14 reading privacy and touch专项

Base: #150 after #195. Separate scenarios privacy / touch, normal and faults unchanged. Requires a rebuilt H11 firmware because h11stack adds now_ms and the UI adds a local back timing sample. No production auth/timeout changes. No actual provider calls.

## Privacy
Start privacy with exclusive COM5, isolated HTTPS and synthetic fixtures. Verify page 1 visible. Start a video of board and terminal (exclude any credentials). Press Enter, do not touch board. Lab suppresses successful Assignment responses with a synthetic 503 until after observation. The final timing must refer to the same successful Assignment as the initial sample; otherwise BLOCKED (race/retry). Internal detach must occur no later than its deadline, which cannot exceed request start + 8000ms. A zero detach after deadline is FAIL. Record actual screen clear separately. Restore responses and verify a strictly newer successful Assignment and visible page.

The detach diagnostic is recorded only if the rendered view's Assignment ticket matches the current timing record. The host also requires the same nonzero ticket in both samples, even if timestamps coincide. A concurrent renewal can therefore leave the sample unavailable; treat it as BLOCKED rather than attributing an older view's detach to a newer Assignment.

503 may trigger the existing immediate recover/hide path. This is evidence for failure-path visibility within the 8s bound, not independent coverage of a permanently stalled coordinator or the physical panel flush. A separate guard-path fault test is still required if such coverage is a release criterion.

The printed PRIVACY MARK includes a conservative remaining lower bound accounting for UART round trip. Video review must account for terminal rendering latency, video frame interval, and marker uncertainty. If marker-to-clear elapsed plus a justified uncertainty bound is <= remaining lower bound, it supports the physical deadline; if uncertainty is unknown, leave BLOCKED. A late result against a conservative lower bound alone does not establish violation. Do not substitute a human yes/no for time evidence.

## Touch
Verify page 1 and start video. Script arms a one-shot 4s media delay and advances web to page 2. At TOUCH NOW tap Return Home once. A firmware H14 back sample is valid only with media_state=1 (LOADING). Local release-to-render <=200ms is a provisional engineering target, not a formal SLA. Physical contact-to-visible response requires video and an agreed target; do not claim physical pass from LVGL timing. Wait for old media to finish and check no stale overlay. Reopen authorized page 2 before revocation. If window missed, retry with fresh fixture.

## Commands
Start-H11Guided.ps1 -Scenario privacy or touch -SerialPort COM5 with explicit FirmwareRepo, BackendRepo, BackendPython, LabCaDir, Lan. Close serial monitor and old server. Both scenarios intentionally exit nonzero if physical evidence is pending. Keep separate reports. No filming pairing codes or real child content. H13 voice and 30 minute combined stress remain separate.

## Physical video supplement
Use h14_video_evidence.py --report REPORT.json --video VIDEO.mp4 --annotation ANNOTATION.json --output SUPPLEMENT.json. The source report is never overwritten; hashes bind the supplement to the report, video, and annotation. This tool performs arithmetic on human-reviewed timestamps, not video recognition. Example annotation (replace all illustrative values):
```json
{"scenario":"privacy","report_utc":"copy exact utc from report","continuous_video_reviewed":true,"first_ms":1200,"last_ms":2200,"uncertainty_ms":100,"uncertainty_basis":"explain measured terminal display and frame timing bound"}
```
Privacy first_ms = marker first visible, last_ms = first fully clear frame (may precede marker). For touch first_ms = finger contact, last_ms = first fully visible home; also supply physical_budget_approved=true and physical_budget_ms only after agreeing a physical target. Do not invent uncertainty; leave BLOCKED if unmeasured. Late relative to conservative privacy lower bound is BLOCKED, not proven failure. Store local synthetic videos only, never film credentials. A separate supplement PASS does not rewrite initial harness exit code.
