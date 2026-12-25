"""用 macOS 內建的 say 念英文，不用網路也不佔模型記憶體。"""

import os
import shutil
import subprocess
import tempfile

VOICE = os.environ.get("LANG_VOICE", "Samantha")


def available():
    return shutil.which("say") is not None


def speak(text, slow=False) -> bytes:
    """WAV 檔內容。文字走 stdin，開頭是 - 也不會被當成參數。"""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "a.wav")
        subprocess.run(
            ["say", "-v", VOICE, "-r", "110" if slow else "170"]
            + ["--data-format=LEI16@22050", "-o", path, "-f", "-"],
            input=text.encode(),
            check=True,
            timeout=60,
        )
        with open(path, "rb") as f:
            return f.read()


if __name__ == "__main__":
    assert speak("Hello.")[:4] == b"RIFF"
    print("OK  speech")
