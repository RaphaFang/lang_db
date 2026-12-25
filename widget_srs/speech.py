"""English audio from the macOS `say` command: no network, no model memory."""

import os
import shutil
import subprocess
import tempfile

VOICE = os.environ.get("LANG_VOICE", "Samantha")


def available():
    return shutil.which("say") is not None


def speak(text, slow=False) -> bytes:
    """WAV bytes. Text goes through stdin, so a leading "-" is not read as an option."""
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
