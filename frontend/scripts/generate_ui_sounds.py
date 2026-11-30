"""Render the original Zhiya UI clips. Requires Python 3 and FFmpeg on PATH."""

from math import exp, pi, sin
from pathlib import Path
from random import Random
import struct
import subprocess
from tempfile import TemporaryDirectory
import wave


RATE = 44100
OUTPUT = Path(__file__).resolve().parents[1] / "public" / "audio" / "ui"


def tone(time, start, pitch, decay, level, partials, attack=0.004):
    t = time - start
    if t < 0:
        return 0
    return level * (1 - exp(-t / attack)) * exp(-t / decay) * sum(
        weight * exp(-t * fade) * sin(2 * pi * pitch * ratio * t)
        for ratio, weight, fade in partials
    )


def wood(time, start, pitch, decay=0.018, level=1):
    return tone(time, start, pitch, decay, level,
                [(1, 1, 0), (1.83, 0.21, 31), (3.06, 0.09, 95)], 0.0016)


def bell(time, start, pitch, level=1):
    return tone(time, start, pitch, 0.088, level,
                [(1, 1, 0), (2.01, 0.24, 17), (2.71, 0.11, 35)], 0.008)


def soft_note(time, start, pitch, decay, level=1):
    return tone(time, start, pitch, decay, level, [(1, 1, 0), (2.002, 0.15, 25)])


def puff(time, center, width):
    return exp(-0.5 * ((time - center) / width) ** 2)


def click(t, grain, _air):
    return wood(t, 0.004, 430) + 0.19 * grain * puff(t, 0.008, 0.004)


def page_flip(t, grain, air):
    # Separate the dry corner lift, the broad sweep and the paper landing.
    lift = 0.32 * puff(t, 0.043, 0.014)
    sweep = 0.72 * puff(t, 0.153, 0.058) * (0.67 + 0.21 * sin(2 * pi * 29 * t))
    landing = 0.50 * puff(t, 0.299, 0.023)
    return grain * (lift + sweep + landing) + air * (sweep + landing) * 0.77 + wood(t, 0.292, 195, 0.020, 0.13)


def navigate(t, grain, _air):
    return soft_note(t, 0.004, 392, 0.042, 0.76) + soft_note(t, 0.045, 523.25, 0.039, 0.4) + 0.08 * grain * puff(t, 0.028, 0.017)


def select(t, grain, _air):
    return wood(t, 0.003, 780, 0.022) + 0.11 * grain * puff(t, 0.012, 0.007)


def success(t, _grain, air):
    return (soft_note(t, 0.002, 523.25, 0.063, 0.68) + soft_note(t, 0.079, 659.25, 0.072, 0.62)
            + soft_note(t, 0.168, 783.99, 0.073, 0.49) + 0.12 * air * puff(t, 0.183, 0.04))


def error(t, _grain, air):
    return (soft_note(t, 0.006, 349.23, 0.041, 0.68) + soft_note(t, 0.065, 293.66, 0.042, 0.40)
            + 0.13 * air * puff(t, 0.024, 0.019))


def open_sheet(t, grain, air):
    return (0.45 * grain + 0.75 * air) * puff(t, 0.075, 0.032) + wood(t, 0.110, 310, 0.021, 0.16)


def toggle(t, grain, _air):
    return wood(t, 0.002, 295, 0.015, 0.75) + wood(t, 0.026, 471, 0.018, 0.51) + 0.10 * grain * puff(t, 0.006, 0.005)


def yaya(t, _grain, air):
    return (0.46 * air * puff(t, 0.105, 0.060) + bell(t, 0.032, 659.25, 0.78)
            + bell(t, 0.126, 880, 0.44) + bell(t, 0.188, 987.77, 0.22))


SOUNDS = (
    ("click-soft", 0.078, 0.49, click),
    ("page-flip", 0.365, 0.56, page_flip),
    ("navigate", 0.147, 0.38, navigate),
    ("select", 0.088, 0.48, select),
    ("success", 0.385, 0.43, success),
    ("error", 0.176, 0.36, error),
    ("open", 0.168, 0.41, open_sheet),
    ("toggle", 0.098, 0.45, toggle),
    ("yaya", 0.440, 0.43, yaya),
)


def render(duration, peak, synth, seed):
    random = Random(seed)
    slow = mid = fast = 0
    audio = []
    for index in range(round(RATE * duration)):
        t = index / RATE
        sample = random.uniform(-1, 1)
        slow += 0.036 * (sample - slow)
        mid += 0.125 * (sample - mid)
        fast += 0.34 * (sample - fast)
        grain = (fast - mid) * 2.8
        air = (mid - slow) * 3.4
        edge = min(1, t / 0.003, (duration - t) / 0.016)
        audio.append(synth(t, grain, air) * edge)
    gain = 32767 * peak / max(map(abs, audio))
    return struct.pack(f"<{len(audio)}h", *(round(s * gain) for s in audio))


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as scratch:
        pcm = Path(scratch) / "clip.wav"
        for seed, (name, duration, peak, synth) in enumerate(SOUNDS, 202610):
            with wave.open(str(pcm), "wb") as wav:
                wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                wav.writeframes(render(duration, peak, synth, seed))
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-i", str(pcm), "-c:a", "libmp3lame", "-b:a", "96k",
                 str(OUTPUT / f"{name}.mp3")],
                check=True,
            )


if __name__ == "__main__":
    main()
