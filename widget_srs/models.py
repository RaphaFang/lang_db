"""Which Ollama models are in memory, and unloading them.

Each Qwen takes about 20 GB once loaded and 36 GB cannot hold both, so only one stays.
loaded() just reads Ollama's list (about 2 ms); it never loads or wakes a model.
"""

import time


def _full(name):
    return name if ":" in name else f"{name}:latest"


def loaded() -> dict[str, int]:
    """{model name: bytes in use}. Raises ConnectionError if Ollama is not running."""
    import ollama

    return {m.model: m.size or 0 for m in ollama.ps().models}


def size_in(models, name):
    """Bytes used by name, or None if it is not loaded."""
    return models.get(_full(name))


def release(name) -> bool:
    """Unload from memory; False if it was not loaded. Ollama finishes running work first."""
    import ollama

    if size_in(loaded(), name) is None:
        return False
    ollama.generate(model=name, keep_alive=0)
    deadline = time.monotonic() + 3
    while size_in(loaded(), name) is not None and time.monotonic() < deadline:
        time.sleep(0.1)  # the list lags a little; return once it is really gone
    return True


if __name__ == "__main__":
    assert size_in({"a:latest": 5}, "a") == 5 and size_in({"a:8b": 5}, "a") is None
    print("OK  models helpers")
