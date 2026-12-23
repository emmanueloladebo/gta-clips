"""Generate the original looped sound effects used by the finishing edits."""
import wave
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[1] / "workers" / "assets" / "sfx"
OUT.mkdir(parents=True, exist_ok=True)
SR = 48000
rng = np.random.default_rng(7)


def save(name: str, samples: np.ndarray) -> None:
    peak = float(np.max(np.abs(samples))) or 1.0
    samples = samples / peak * 0.85
    pcm = np.int16(np.clip(samples, -1, 1) * 32767)
    stereo = np.column_stack([pcm, pcm]).reshape(-1)
    with wave.open(str(OUT / name), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(stereo.tobytes())


# Punch Pop: tight low thump every 2.0s.
dur = 2.0
t = np.arange(int(SR * dur)) / SR
freq = 95 * np.exp(-t * 7.0) + 44
phase = 2 * np.pi * np.cumsum(freq) / SR
thump = np.sin(phase) * np.exp(-t * 16.0)
click = rng.normal(0, 1, len(t)) * np.exp(-t * 180.0) * 0.12
save("punch_pop.wav", thump + click)

# White Flare: airy whoosh + bright sparkle every 3.2s.
dur = 3.2
t = np.arange(int(SR * dur)) / SR
noise = rng.normal(0, 1, len(t))
for _ in range(2):
    noise = np.convolve(noise, np.ones(8) / 8, mode="same")
env = np.exp(-t * 5.5) * (0.9 + 0.1 * np.sin(2 * np.pi * 9 * t))
sparkle_env = np.exp(-((t - 0.30) / 0.09) ** 2) * 0.5
sparkle = (
    np.sin(2 * np.pi * 1760 * t)
    + 0.6 * np.sin(2 * np.pi * 2637 * t)
    + 0.35 * np.sin(2 * np.pi * 3520 * t)
) * (sparkle_env + 0.25 * np.exp(-t * 9))
save("white_flare.wav", noise * env * 0.75 + sparkle * 0.22)

# Speaker Spotlight: soft pop + short airy slide every 3.0s.
dur = 3.0
t = np.arange(int(SR * dur)) / SR
freq = 520 * np.exp(-t * 24.0) + 170
phase = 2 * np.pi * np.cumsum(freq) / SR
pop = np.sin(phase) * np.exp(-t * 42.0)
slide_noise = rng.normal(0, 1, len(t))
for _ in range(2):
    slide_noise = np.convolve(slide_noise, np.ones(10) / 10, mode="same")
slide_env = np.exp(-t * 7.5) * (1 - np.exp(-t * 70))
save("speaker_spotlight.wav", pop * 0.8 + slide_noise * slide_env * 0.55)

for f in sorted(OUT.glob("*.wav")):
    print(f.name, f.stat().st_size)
