# H11 guided v2 (isolated lab)
- Page 1 blue with one white circle; page 2 orange with two white circles; page 3 text only. The original backend unit fixture was transparent; READY alone does not establish physical rendering.
- Use a new firmware build for the explicit local `pair` command. Close other serial monitors first; install pyserial in the backend venv. Run Start-H11Guided.ps1 with -SerialPort COM5; omit it for manual pairing. No flash or Wi-Fi credential persistence is performed. USB driver may reset on open; check IP and clock, reconnect manually if necessary.
- Operator still confirms the screen fingerprint and image/content observations. A claim queued response is not authorization success.
- Automatic serial collection retains only allowlisted Wi-Fi/media/attach samples, not raw UART, pairing strings, claim codes or bearer tokens. It checks Wi-Fi status; it does not automatically configure Wi-Fi.
- Only the isolated scratch fixture may simulate recent guardian authentication; production permissions unchanged. Retry once only for REAUTH_REQUIRED; other 403 codes are failures.
- Early page 2 in normal mode is BLOCKED for initial and device-turn evidence, not a false PASS; continue remaining checks. Faults scenario cannot recover an early turn.
- Normal mode also checks page 2 picture and resume. Physical screen confirmation is still required. Use a new report file for each scenario.
- Run Python unittest discovery in hardware/tests/integration for test_h11_guided.py and test_h11_serial.py; run host loopback and firmware build before board acceptance. No merge before these checks.
