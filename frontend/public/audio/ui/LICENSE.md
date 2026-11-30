# Zhiya Sound Identity

The nine MP3 files in this directory were synthesized specifically for Zhiya from original resonators, envelopes and filtered noise. They use no samples, recordings or third-party audio. The generated audio is available under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/), including for commercial use.

| Clip | Sound design |
| --- | --- |
| click-soft.mp3 | A short, soft knock on wood |
| page-flip.mp3 | A dry paper corner lift, rustle and landing |
| navigate.mp3 | Two soft, ascending notes |
| select.mp3 | A crisp wooden tap |
| success.mp3 | Three warm, ascending notes |
| error.mp3 | Two low, rounded notes |
| open.mp3 | Paper unfolding with a light air sweep |
| toggle.mp3 | Two quick wooden taps |
| yaya.mp3 | A small wind chime over filtered air |

Regenerate the audio with `python frontend/scripts/generate_ui_sounds.py` and FFmpeg on PATH. The source duration is 78–440 ms across the nine mono clips. MP3 frame padding can extend the container duration.

## Settings icons

The `Volume2` and `VolumeX` icons in `UiSoundSettings.vue` are from Lucide. See the [Lucide license](https://lucide.dev/license).

```text
ISC License

Copyright (c) 2026 Lucide Icons and Contributors

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```
