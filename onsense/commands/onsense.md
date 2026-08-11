---
description: "onSense — turn your phone into the AI's eyes and sensors. /onsense [see|sensors|photos|photo <id>|all]"
allowed-tools:
  - "mcp__onsense__get_live_frame"
  - "mcp__onsense__read_sensors"
  - "mcp__onsense__recent_photos"
  - "mcp__onsense__get_photo"
  - "mcp__onsense__rename_photo"
---

Branch on `$ARGUMENTS` (empty → **see**). Keep responses short.

- see / look / camera / (empty) → `get_live_frame` → describe what you see concisely (transcribe any text verbatim). If dark/blurry, add a one-liner: "hold the phone steady on the target".
- sensors / status → `read_sensors` → summarize as battery, illuminance, and posture (lying/upright/tilted).
- photos → `recent_photos` → a simple table of **number (1, 2, 3 — assigned by you, so the user has something to point at)**, filename, date. Keep the number→id mapping for the follow-up.
- photo N → the user's N is that display number, NOT the MediaStore id. Map it back to the real id (run `recent_photos` first if you don't have the list), then `get_photo(id)`.
  `get_photo` saves the file and returns its path. Look at the image, then **always** `rename_photo(path, "<what it shows>")` — e.g. "whiteboard sprint plan". You have already seen it, so this costs nothing; skipping it leaves the user with an unreadable `photo_1000024531.jpg`. Report the final saved path in one short line.
- all → `read_sensors` + `get_live_frame` together.

On failure ("phone unreachable"): a one-line note to check that the phone app is **sharing** and on the same Wi-Fi.

$ARGUMENTS
