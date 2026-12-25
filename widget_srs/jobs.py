"""背景工作：第一步逐字產生卡片草稿，第二步算向量，各由介面上的按鈕啟動。

介面把字丟進來就能繼續做別的事。一次只跑一個模型工作：兩個 Qwen 載入後各約 20GB，
36GB 的機器放不下。開始一步之前會先把另一步的模型移出記憶體；兩步都按了，就先寫完卡片再算向量。

草稿存在 drafts.json，重開程式也不會不見；存進 voc_t 或捨棄後才刪掉。
"""

import json
import os
import threading
import uuid

from . import add_words, embed, llm, models, review

DRAFTS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "drafts.json")

QUEUED, WORKING, READY, ERROR = "queued", "working", "ready", "error"


class Worker:
    def __init__(self, path=DRAFTS_FILE, start=True):
        self.path = path
        self.cond = threading.Condition()
        self.drafts = self._load()  # [{id, input, status, card, error}, ...] 依加入順序
        self.embedding = None  # 補算中：(完成數, 總數)
        self.embed_error = None
        self.embed_wanted = False  # 按了「計算向量」，還沒輪到
        self.embedded = []  # 這次開程式以來算好的 [(id, word), ...]，新的在前
        if start:
            threading.Thread(target=self._run, daemon=True).start()

    # ---- 介面呼叫 ----

    def submit(self, words):
        with self.cond:
            pending = {d["input"].lower() for d in self.drafts}
            for w in words:
                if w.lower() not in pending:
                    pending.add(w.lower())
                    self.drafts.append(
                        {
                            "id": uuid.uuid4().hex,
                            "input": w,
                            "status": QUEUED,
                            "card": None,
                            "error": None,
                        }
                    )
            self._changed()

    def retry(self, draft_id):
        with self.cond:
            for d in self.drafts:
                if d["id"] == draft_id:
                    d.update(status=QUEUED, card=None, error=None)
            self._changed()

    def remove(self, draft_id):
        with self.cond:
            self.drafts = [d for d in self.drafts if d["id"] != draft_id]
            self._changed()

    def request_embeddings(self):
        with self.cond:
            self.embed_wanted = True
            self.embed_error = None
            self._changed()

    def snapshot(self):
        with self.cond:
            return [dict(d) for d in self.drafts]

    def writing(self):
        with self.cond:
            return any(d["status"] in (QUEUED, WORKING) for d in self.drafts)

    def embed_busy(self):
        with self.cond:
            return self.embed_wanted or self.embedding is not None

    # ---- 內部 ----

    def _load(self):
        if not os.path.isfile(self.path):
            return []
        with open(self.path, encoding="utf-8") as f:
            drafts = json.load(f)
        for d in drafts:
            if d["status"] == WORKING:  # 上次產生到一半就關掉了
                d["status"] = QUEUED
        return drafts

    def _changed(self):
        """呼叫時必須持有 self.cond。先寫暫存檔再換名，避免寫到一半壞掉。"""
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.drafts, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
        self.cond.notify_all()

    def _next(self):
        """等到有事做。回傳要產生的草稿，或 None 代表該補算向量。"""
        with self.cond:
            while True:
                for d in self.drafts:
                    if d["status"] == QUEUED:
                        d["status"] = WORKING
                        self._changed()
                        return d
                if self.embed_wanted:
                    self.embed_wanted = False
                    self.embedding = (0, 0)  # 還不知道有幾個字
                    return None
                self.cond.wait()

    def _run(self):
        while True:
            draft = self._next()
            if draft is None:
                self._embed()
            else:
                self._generate(draft)

    def _generate(self, draft):
        try:
            if not llm.is_claude():
                models.release(embed.MODEL)
            cards = add_words.generate([draft["input"]])
            if len(cards) != 1:
                raise ValueError(f"模型回了 {len(cards)} 張卡片，預期 1 張。")
            result = {"status": READY, "card": cards[0].model_dump(), "error": None}
        except Exception as e:  # 模型沒開、格式不對等等：留給介面顯示，可以重試
            result = {"status": ERROR, "error": f"{type(e).__name__}: {e}"}
        with self.cond:
            draft.update(result)
            self._changed()

    def _embed(self):
        def progress(done, total):
            self.embedding = (done, total)

        try:
            with review.get_conn() as conn:
                todo = embed.missing(conn)
                if todo:
                    progress(0, len(todo))
                    if not llm.is_claude():
                        models.release(llm.MODEL)
                    try:
                        embed.backfill(conn, progress)
                    finally:  # 中途失敗也列出已經算好的
                        conn.rollback()
                        left = set(embed.missing(conn))
                        done = [w for w in todo if w not in left]
                        self.embedded = done[::-1] + self.embedded
        except Exception as e:
            self.embed_error = f"{type(e).__name__}: {e}"
        finally:
            self.embedding = None


def _selfcheck():
    import tempfile
    import time

    real = (
        add_words.generate,
        embed.missing,
        embed.backfill,
        review.get_conn,
        models.release,
    )
    path = os.path.join(tempfile.mkdtemp(), "drafts.json")

    def fake(words):
        if words == ["bad"]:
            raise RuntimeError("boom")
        return [
            add_words.Card(
                word=words[0], definition="d", daily_sentence="a", academic_sentence="b"
            )
        ]

    class NoConn:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def rollback(self):
            pass

    todo, log = [(1, "pivot"), (2, "sway")], []

    def fake_backfill(conn, on_progress):
        log.append("embed")
        todo.pop(0)
        on_progress(1, 2)
        raise RuntimeError("半路斷線")

    try:
        add_words.generate = fake
        embed.missing = lambda conn: list(todo)
        embed.backfill = fake_backfill
        review.get_conn = NoConn
        models.release = lambda name: log.append(name)
        w = Worker(path)
        w.submit(["pivot", "bad", "Pivot"])
        for _ in range(100):
            if all(d["status"] in (READY, ERROR) for d in w.snapshot()):
                break
            time.sleep(0.02)
        got = [(d["input"], d["status"]) for d in w.snapshot()]
        assert got == [("pivot", READY), ("bad", ERROR)], got  # 重複的字只收一次
        assert embed.MODEL in log and "embed" not in log  # 沒按按鈕就不算向量
        log.clear()
        w.request_embeddings()
        for _ in range(100):
            if not w.embed_busy():
                break
            time.sleep(0.02)
        assert log == [llm.MODEL, "embed"], log  # 先移走寫卡片的模型
        assert w.embedded == [(1, "pivot")] and "半路斷線" in w.embed_error
        # 重新載入：草稿還在，做到一半的回到排隊
        with w.cond:
            w.drafts[0]["status"] = WORKING
            w._changed()
        assert Worker(path, start=False).drafts[0]["status"] == QUEUED
        w.remove(w.snapshot()[0]["id"])
        assert [d["input"] for d in w.snapshot()] == ["bad"]
    finally:
        (
            add_words.generate,
            embed.missing,
            embed.backfill,
            review.get_conn,
            models.release,
        ) = real
    print("OK  jobs.Worker")


if __name__ == "__main__":
    _selfcheck()
