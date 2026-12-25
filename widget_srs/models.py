"""Ollama 裡的模型現在在不在記憶體，以及把它請出去。

兩個 Qwen 載入後各約 20GB，36GB 的機器放不下，所以一次只留一個。
loaded() 只是問 Ollama 的清單（約 2 毫秒），不會載入或喚醒模型。
"""

import time


def _full(name):
    return name if ":" in name else f"{name}:latest"


def loaded() -> dict[str, int]:
    """{模型名稱: 佔用的 bytes}。Ollama 沒開會丟 ConnectionError。"""
    import ollama

    return {m.model: m.size or 0 for m in ollama.ps().models}


def size_in(models, name):
    """name 佔用的 bytes；沒載入回傳 None。"""
    return models.get(_full(name))


def release(name) -> bool:
    """從記憶體移除；本來就沒載入回傳 False。正在用的話，Ollama 會等它做完才移除。"""
    import ollama

    if size_in(loaded(), name) is None:
        return False
    ollama.generate(model=name, keep_alive=0)
    deadline = time.monotonic() + 3
    while size_in(loaded(), name) is not None and time.monotonic() < deadline:
        time.sleep(0.1)  # 清單要一下子才會更新，等到真的移除再回去
    return True


if __name__ == "__main__":
    assert size_in({"a:latest": 5}, "a") == 5 and size_in({"a:8b": 5}, "a") is None
    print("OK  models helpers")
