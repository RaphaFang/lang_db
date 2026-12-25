"""Background work: step 1 writes card drafts one by one, step 2 computes vectors.
Each step is started by its own button in the UI.

The UI drops words in and stays usable. Only one model job runs at a time: each Qwen takes
about 20 GB once loaded, and 36 GB cannot hold both. A step unloads the other step's model
before it starts; if both are requested, cards come first.

Drafts live in drafts.json, so they survive a restart. They are removed once saved to
voc_t or discarded.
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
        self.drafts = (
            self._load()
        )  # [{id, input, status, card, error}, ...] in order added
        self.embedding = None  # while running: (done, total)
        self.embed_error = None
        self.embed_wanted = False  # Compute vectors was pressed, waiting its turn
        self.embedded = []  # done since the app started: [(id, word), ...], newest first
        if start:
            threading.Thread(target=self._run, daemon=True).start()

    # ---- called by the UI ----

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

    # ---- internal ----

    def _load(self):
        if not os.path.isfile(self.path):
            return []
        with open(self.path, encoding="utf-8") as f:
            drafts = json.load(f)
        for d in drafts:
            if d["status"] == WORKING:  # the app was closed while writing this one
                d["status"] = QUEUED
        return drafts

    def _changed(self):
        """Call with self.cond held. Writes a temp file, then renames, so it never half-writes."""
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.drafts, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
        self.cond.notify_all()

    def _next(self):
        """Wait for work. Returns the draft to write, or None when vectors are due."""
        with self.cond:
            while True:
                for d in self.drafts:
                    if d["status"] == QUEUED:
                        d["status"] = WORKING
                        self._changed()
                        return d
                if self.embed_wanted:
                    self.embed_wanted = False
                    self.embedding = (0, 0)  # word count not known yet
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
                raise ValueError(f"The model returned {len(cards)} cards, expected 1.")
            result = {"status": READY, "card": cards[0].model_dump(), "error": None}
        except (
            Exception
        ) as e:  # model off, bad format, ...: shown in the UI, can be retried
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
                    finally:  # after a failure, still list the finished ones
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
        raise RuntimeError("connection lost")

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
        assert got == [("pivot", READY), ("bad", ERROR)], (
            got
        )  # duplicates are accepted once
        assert (
            embed.MODEL in log and "embed" not in log
        )  # no vectors without the button
        log.clear()
        w.request_embeddings()
        for _ in range(100):
            if not w.embed_busy():
                break
            time.sleep(0.02)
        assert log == [llm.MODEL, "embed"], log  # the card model is unloaded first
        assert w.embedded == [(1, "pivot")] and "connection lost" in w.embed_error
        # reload: drafts survive, a half-done one is queued again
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
