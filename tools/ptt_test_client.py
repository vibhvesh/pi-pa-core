#!/usr/bin/env python3
"""Command-line PTT client: talk to the PA from a laptop (tone or WAV file).
Also the reference implementation of the /ws/ptt protocol for other apps.

  python3 tools/ptt_test_client.py ws://10.42.0.1/ws/ptt --name Test --seconds 3
  python3 tools/ptt_test_client.py wss://10.42.0.1/ws/ptt --insecure --wav hello.wav
Requires: pip install websockets"""
import argparse
import json
import math
import ssl
import struct
import time
import wave

from websockets.sync.client import connect

RATE = 12000


def tone(seconds, freq=440.0):
    n = int(RATE * seconds)
    return b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / RATE))) for i in range(n))


def wav_pcm(path):
    with wave.open(path) as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise SystemExit("WAV must be 16-bit mono (ffmpeg -i in -ac 1 -ar 12000 out.wav)")
        return w.readframes(w.getnframes()), w.getframerate()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--name", default="CLI")
    ap.add_argument("--pin", default="")
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--wav")
    ap.add_argument("--insecure", action="store_true", help="accept the Pi's self-signed cert")
    a = ap.parse_args()
    pcm, rate = (wav_pcm(a.wav) if a.wav else (tone(a.seconds), RATE))
    ctx = None
    if a.url.startswith("wss") and a.insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    with connect(a.url, ssl=ctx) as ws:
        ws.send(json.dumps({"t": "hello", "name": a.name, "pin": a.pin, "format": "pcm16", "rate": rate}))
        print("<", ws.recv())
        ws.send(json.dumps({"t": "claim"}))
        while True:
            m = json.loads(ws.recv())
            print("<", m)
            if m["t"] in ("granted", "busy", "error"):
                break
        if m["t"] != "granted":
            return
        step = int(rate * 0.02) * 2  # 20 ms frames, paced in real time
        t0 = time.monotonic()
        for i, off in enumerate(range(0, len(pcm), step)):
            ws.send(pcm[off:off + step])
            time.sleep(max(0, t0 + (i + 1) * 0.02 - time.monotonic()))
        ws.send(json.dumps({"t": "release"}))
        print("sent %.1fs of audio" % (len(pcm) / 2 / rate))


if __name__ == "__main__":
    main()
