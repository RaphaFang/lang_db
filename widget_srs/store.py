"""放在 data/ 的小型 JSON 檔：介面設定、模型寫好的短文與辨析。字庫和複習紀錄在 Postgres。"""

import json
import os
import threading
import uuid
from datetime import datetime

DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
_lock = threading.Lock()


def load(name, default):
    path = os.path.join(DIR, f"{name}.json")
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(name, value):
    """先寫暫存檔再換名，避免寫到一半壞掉。"""
    os.makedirs(DIR, exist_ok=True)
    path = os.path.join(DIR, f"{name}.json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def add(name, entry) -> str:
    """把一筆放到清單最前面，回傳它的 id。"""
    entry = {
        "id": uuid.uuid4().hex,
        "at": datetime.now().isoformat(timespec="minutes"),
        **entry,
    }
    with _lock:
        save(name, [entry, *load(name, [])])
    return entry["id"]


def remove(name, entry_id):
    with _lock:
        save(name, [e for e in load(name, []) if e["id"] != entry_id])


if __name__ == "__main__":
    import tempfile

    DIR = tempfile.mkdtemp()
    a, b = add("x", {"n": 1}), add("x", {"n": 2})
    assert [e["n"] for e in load("x", [])] == [2, 1]
    remove("x", b)
    assert [e["id"] for e in load("x", [])] == [a] and load("none", 7) == 7
    print("OK  store")
