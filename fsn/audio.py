"""音声の連結・間の挿入・ラウドネス調整・MP3化・無音検査（ffmpeg を使う）。"""

from __future__ import annotations

import io
import json
import re
import subprocess
import wave
from pathlib import Path


class Timeline:
    """16bit モノラルPCMを順に足していく。"""

    def __init__(self, sample_rate: int):
        self.sr = sample_rate
        self.pcm = bytearray()

    @property
    def seconds(self) -> float:
        return len(self.pcm) / 2 / self.sr

    def add_silence(self, seconds: float) -> None:
        self.pcm += b"\x00\x00" * int(self.sr * seconds)

    def add_wav(self, data: bytes) -> None:
        with wave.open(io.BytesIO(data)) as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                raise ValueError("モノラル16bitのWAVのみ対応しています")
            if w.getframerate() != self.sr:
                raise ValueError(f"サンプリング周波数が違います: {w.getframerate()} != {self.sr}")
            self.pcm += w.readframes(w.getnframes())

    def write_wav(self, path: Path) -> None:
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sr)
            w.writeframes(bytes(self.pcm))


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def to_mp3(wav: Path, mp3: Path, cfg: dict, title: str = "", artist: str = "") -> None:
    """2パスの loudnorm で音量をそろえ、MP3にする。"""
    a = cfg["audio"]
    target = f"I={a['loudness_lufs']}:TP={a['true_peak']}:LRA=11"
    first = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav),
                  "-af", f"loudnorm={target}:print_format=json", "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", first.stderr, re.S)
    filt = f"loudnorm={target}"
    if m:
        st = json.loads(m.group(0))
        filt += (f":measured_I={st['input_i']}:measured_TP={st['input_tp']}"
                 f":measured_LRA={st['input_lra']}:measured_thresh={st['input_thresh']}"
                 f":offset={st['target_offset']}:linear=true")
    mp3.parent.mkdir(parents=True, exist_ok=True)
    _run(["ffmpeg", "-hide_banner", "-nostats", "-y", "-i", str(wav), "-af", filt,
          "-ar", str(a["sample_rate"]), "-ac", "1", "-c:a", "libmp3lame", "-b:a", a["bitrate"],
          "-metadata", f"title={title}", "-metadata", f"artist={artist}", str(mp3)])


def duration(path: Path) -> float:
    out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=nw=1:nk=1", str(path)])
    return float(out.stdout.strip())


def long_silences(path: Path, threshold_db: float, min_seconds: float) -> list[tuple[float, float]]:
    """min_seconds 以上続く無音の（開始秒, 長さ）一覧。"""
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", f"silencedetect=noise={threshold_db}dB:d={min_seconds}", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    ).stderr
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", out)]
    lens = [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", out)]
    return list(zip(starts, lens + [0.0] * (len(starts) - len(lens))))
