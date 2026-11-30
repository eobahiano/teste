#!/usr/bin/env python3
"""Generates the game's sound effects as WAV files in assets/ (no external audio needed)."""
import math
import os
import random
import struct
import wave

RATE = 22050
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")


def write(name, samples):
    path = os.path.join(OUT, name + ".wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        frames = b"".join(struct.pack("<h", int(max(-1, min(1, s)) * 0.8 * 32767)) for s in samples)
        w.writeframes(frames)
    print("wrote", path, len(samples) / RATE, "s")


def noise_burst(seconds, decay):
    n = int(RATE * seconds)
    return [(random.random() * 2 - 1) * math.exp(-decay * i / RATE) for i in range(n)]


def tone(freq_from, freq_to, seconds, volume=1.0, decay=0.0):
    n = int(RATE * seconds)
    out, phase = [], 0.0
    for i in range(n):
        t = i / n
        f = freq_from + (freq_to - freq_from) * t
        phase += 2 * math.pi * f / RATE
        out.append(volume * math.sin(phase) * math.exp(-decay * i / RATE))
    return out


def mix(*parts):
    n = max(len(p) for p in parts)
    return [sum(p[i] for p in parts if i < len(p)) / len(parts) for i in range(n)]


random.seed(7)
os.makedirs(OUT, exist_ok=True)

# gunshot: sharp noise crack with a low thump
write("shot", mix(noise_burst(0.18, 30), tone(180, 60, 0.18, 0.8, 18)))
# knife swish: short filtered noise
swish = noise_burst(0.2, 14)
write("knife", [s * (0.5 + 0.5 * math.sin(i / 6)) for i, s in enumerate(swish)])
# reload: two mechanical clicks
click = noise_burst(0.02, 200)
write("reload", click + [0] * int(RATE * 0.35) + click)
# hurt: low thud
write("hurt", tone(120, 70, 0.25, 0.9, 10))
# enemy shot: higher pop
write("enemy_shot", mix(noise_burst(0.1, 40), tone(520, 300, 0.1, 0.4, 25)))
# death: falling tone
write("death", tone(330, 45, 0.9, 0.9, 2.5))
# wave start: rising three notes
notes = []
for f in (330, 440, 554):
    notes += tone(f, f, 0.14, 0.6, 6)
write("wave", notes)
