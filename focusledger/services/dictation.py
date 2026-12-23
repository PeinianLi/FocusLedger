"""Local streaming dictation for the dashboard. Model download is explicit and offline thereafter."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import tarfile
import tempfile
import threading
import time
import uuid

MODEL = "sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05"
ARCHIVE_SHA256 = "fa5f63d618e5a01526e275a358bb7772e403f84808a4769fba52cffd8160bf74"
FILES = {
    "encoder": "encoder.int8.onnx",
    "decoder": "decoder.onnx",
    "joiner": "joiner.int8.onnx",
    "tokens": "tokens.txt",
}
RATE = 16000
MAX_CHUNK = RATE * 2  # one second of mono int16
IDLE_SECONDS = 20
MAX_SECONDS = 120


def install(data_dir: Path) -> Path:
    """Fetch the pinned upstream release once. Do not extract arbitrary tar paths."""
    import urllib.request

    parent = data_dir / "models"
    parent.mkdir(exist_ok=True, parents=True)
    dest = parent / MODEL
    if all((dest / name).is_file() for name in FILES.values()):
        return dest
    url = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{MODEL}.tar.bz2"
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        archive = Path(tmp) / "model.tar.bz2"
        with urllib.request.urlopen(url, timeout=90) as response, archive.open("xb") as out:
            shutil.copyfileobj(response, out)
        with archive.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != ARCHIVE_SHA256:
                raise ValueError("Voice model checksum mismatch")
        stage = Path(tmp) / "model"
        stage.mkdir()
        with tarfile.open(archive, "r|bz2") as tar:
            for member in tar:
                filename = member.name.removeprefix("./").removeprefix(MODEL + "/")
                if not member.isfile() or filename not in (*FILES.values(), "test_wavs/0.wav"):
                    continue
                target = stage / filename
                target.parent.mkdir(exist_ok=True)
                with tar.extractfile(member) as src, target.open("xb") as out:
                    shutil.copyfileobj(src, out)
        if not all((stage / name).is_file() for name in FILES.values()):
            raise ValueError("Voice model archive is incomplete")
        dest.mkdir(exist_ok=True)
        for file in stage.rglob("*"):
            if file.is_file():
                target = dest / file.relative_to(stage)
                target.parent.mkdir(exist_ok=True)
                file.replace(target)
    return dest


class DictationError(Exception):
    """Only fixed, safe error strings reach the browser."""


def _load_recognizer(directory: Path):
    paths = {key: str(directory / name) for key, name in FILES.items()}
    if not all(Path(path).is_file() for path in paths.values()):
        raise DictationError("未安装本地语音模型。请按 CLI 手册的语音输入步骤安装。")
    try:
        import sherpa_onnx
    except (OSError, ImportError):
        raise DictationError("当前 Python 环境未安装语音组件，请用项目虚拟环境启动看板。") from None
    return sherpa_onnx.OnlineRecognizer.from_transducer(**paths, num_threads=2, provider="cpu")


class Dictation:
    """At most one live utterance per dashboard. Only the browser opens the microphone."""

    def __init__(self, data_dir: Path):
        self.directory = data_dir / "models" / MODEL
        self.lock = threading.Lock()
        self.model = None
        self.stream = None
        self.token = None
        self.timer = None
        self.last_seen = 0.0
        self.received = 0

    def _clear(self):
        if self.timer is not None:
            self.timer.cancel()
        self.timer = self.stream = self.token = None

    def _arm(self, token, delay):
        self.timer = threading.Timer(delay, self._expire, args=(token,))
        self.timer.daemon = True
        self.timer.start()

    def _expire(self, token):
        with self.lock:
            if self.token != token:
                return
            remaining = IDLE_SECONDS - (time.monotonic() - self.last_seen)
            if remaining <= 0:
                self._clear()
            else:
                self._arm(token, remaining)

    def handle(self, action: str, token: str, data: bytes) -> dict:
        with self.lock:
            now = time.monotonic()
            if self.stream is not None and now - self.last_seen >= IDLE_SECONDS:
                self._clear()
            if action == "start":
                if self.stream is not None:
                    raise DictationError("其他页面正在听写，请先停止。")
                if self.model is None:
                    self.model = _load_recognizer(self.directory)
                self.stream = self.model.create_stream()
                self.token = uuid.uuid4().hex
                self.received = 0
                self.last_seen = time.monotonic()
                self._arm(self.token, IDLE_SECONDS)
                return {"token": self.token, "seconds": MAX_SECONDS}
            if not token or token != self.token:
                raise DictationError("听写已结束，请重新点击麦克风。")
            if action == "cancel":
                self._clear()
                return {}
            if action not in ("audio", "finish") or len(data) > MAX_CHUNK or len(data) % 2:
                raise DictationError("无效的音频片段。")
            self.last_seen = now
            try:
                import numpy as np

                self.received += len(data)
                if self.received > MAX_CHUNK * (MAX_SECONDS + 1):
                    raise DictationError("已达到单次听写时限。")
                if data:
                    audio = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
                    self.stream.accept_waveform(RATE, audio)
                if action == "finish":
                    # Leave room for two decoder frames plus the last partial syllable.
                    self.stream.accept_waveform(RATE, np.zeros(RATE * 3 // 2, dtype=np.float32))
                    self.stream.input_finished()
                while self.model.is_ready(self.stream):
                    self.model.decode_stream(self.stream)
                text = self.model.get_result(self.stream).strip()
            except Exception:
                self._clear()
                raise
            if action == "finish":
                self._clear()
            return {"text": text}


if __name__ == "__main__":
    import argparse
    from focusledger.config import load_config

    parser = argparse.ArgumentParser(description="Install the optional local dictation model")
    parser.add_argument("--install", action="store_true", required=True)
    parser.parse_args()
    print(install(load_config().data_dir))
