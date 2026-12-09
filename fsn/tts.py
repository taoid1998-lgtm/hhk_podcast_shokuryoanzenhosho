"""音声合成（VOICEVOX CORE）と読み検査。

- VoicevoxEngine：実際の音声合成（音声モデルが必要＝利用規約への同意後）
- Reader：Open JTalk辞書だけで読み（カナ）を出す。音声モデル不要
- FakeEngine：試験用。文字数に応じた長さの音を出す
"""

from __future__ import annotations

import dataclasses
import io
import math
import os
import struct
import wave
from pathlib import Path

from .config import DictEntry

DEFAULT_VV_DIR = Path(os.environ.get("VOICEVOX_DIR", "voicevox"))
DICT_SUBDIR = "dict/open_jtalk_dic_utf_8-1.11"


def _user_dict(entries: list[DictEntry]):
    from voicevox_core import UserDictWord
    from voicevox_core.blocking import UserDict

    d = UserDict()
    for e in entries:
        d.add_word(UserDictWord(
            surface=e.surface, pronunciation=e.pronunciation, accent_type=e.accent_type,
            word_type=e.word_type, priority=e.priority,
        ))
    return d


def _open_jtalk(vv_dir: Path, entries: list[DictEntry]):
    from voicevox_core.blocking import OpenJtalk

    oj = OpenJtalk(str(vv_dir / DICT_SUBDIR))
    if entries:
        oj.use_user_dict(_user_dict(entries))
    return oj


class Reader:
    """読み（カナ）だけを出す。音声モデルもONNX Runtimeも使わない。"""

    def __init__(self, entries: list[DictEntry], vv_dir: Path = DEFAULT_VV_DIR):
        self.oj = _open_jtalk(vv_dir, entries)

    def kana(self, text: str) -> str:
        from voicevox_core import AudioQuery

        return AudioQuery.from_accent_phrases(self.oj.analyze(text)).kana


def find_onnxruntime(vv_dir: Path) -> Path:
    """ダウンローダーが置いたONNX Runtime（版はダウンローダー次第）を探す。"""
    lib = vv_dir / "onnxruntime" / "lib"
    found = sorted(
        lib.glob("libvoicevox_onnxruntime.so.*"),
        key=lambda p: [int(x) for x in p.name.split(".so.")[1].split(".") if x.isdigit()],
    )
    if not found:
        raise FileNotFoundError(f"ONNX Runtime がありません: {lib}（VOICEVOXの準備を確認）")
    return found[-1].resolve()


class VoicevoxEngine:
    def __init__(self, voice: dict, entries: list[DictEntry], vv_dir: Path = DEFAULT_VV_DIR):
        from voicevox_core.blocking import Onnxruntime, Synthesizer, VoiceModelFile

        ort = Onnxruntime.load_once(filename=str(find_onnxruntime(vv_dir)))
        self.syn = Synthesizer(ort, _open_jtalk(vv_dir, entries), cpu_num_threads=max(os.cpu_count() or 2, 2))
        self.voice = voice
        vvm = vv_dir / "models" / "vvms" / voice["vvm"]
        if not vvm.exists():
            raise FileNotFoundError(f"音声モデルがありません: {vvm}（VOICEVOXの準備を確認）")
        with VoiceModelFile.open(str(vvm)) as model:
            self.syn.load_voice_model(model)
            self.style_id = self._find_style(model.metas, voice["character"], voice["style"])

    @staticmethod
    def _find_style(metas, character: str, style: str) -> int:
        for c in metas:
            if c.name == character:
                singing = {"sing", "singing_teacher", "frame_decode"}
                talk = [s for s in c.styles if str(getattr(s, "type", "talk")).lower() not in singing]
                for s in talk:
                    if s.name.strip() == style:
                        return s.id
                names = [(s.name, str(getattr(s, "type", ""))) for s in c.styles]
                raise ValueError(f"{character} にスタイル「{style}」がありません（{names}）")
        raise ValueError(f"音声モデルに {character} がいません（{[c.name for c in metas]}）")

    @property
    def credit(self) -> str:
        return f"VOICEVOX:{self.voice['character']}"

    def query(self, text: str):
        q = self.syn.create_audio_query(text, self.style_id)
        v = self.voice
        return dataclasses.replace(
            q,
            speed_scale=float(v.get("speed", 1.0)),
            pitch_scale=float(v.get("pitch", 0.0)),
            intonation_scale=float(v.get("intonation", 1.0)),
            volume_scale=float(v.get("volume", 1.0)),
            pre_phoneme_length=0.05,
            post_phoneme_length=0.05,
        )

    def kana(self, text: str) -> str:
        return self.syn.create_audio_query(text, self.style_id).kana

    def synth(self, text: str) -> bytes:
        return self.syn.synthesis(self.query(text), self.style_id)


class FakeEngine:
    """試験用。1文字0.13秒の小さな音を返す。"""

    credit = "VOICEVOX:試験"

    def __init__(self, sample_rate: int = 24000):
        self.sr = sample_rate

    def kana(self, text: str) -> str:
        return text

    def synth(self, text: str) -> bytes:
        n = int(self.sr * max(0.3, 0.13 * len(text)))
        frames = b"".join(
            struct.pack("<h", int(6000 * math.sin(2 * math.pi * 220 * i / self.sr))) for i in range(n)
        )
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sr)
            w.writeframes(frames)
        return buf.getvalue()
