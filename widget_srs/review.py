"""DB glue for the FSRS scheduler (widget_srs/fsrs.py).

  due_cards(conn)              -> what to review today (overdue first, then a few new)
  preview(conn, id)            -> days until next review for each rating
  apply_review(conn, id, r)    -> run FSRS, update learning_t, log to review_log_t
  train(conn)                  -> fit weights on review_log_t, save weights.json

Weights load order: weights.json if present (your trained ones) else DEFAULT_W.
Uses the same psycopg connection settings as main.py.
"""

import os
import json
from datetime import datetime, timedelta, timezone

import psycopg
from . import fsrs

WEIGHTS_PATH = os.path.join(os.path.dirname(__file__), "weights.json")
NEW_PER_DAY = 10  # max new words per day, so they do not crowd out due ones


def get_conn():
    return psycopg.connect(
        host="127.0.0.1",
        port=5432,
        dbname=os.environ.get("LANG_DB", "lang"),
        user=os.environ.get("PSQL_USER", ""),
        password=os.environ.get("DB_PASSWORD", ""),
    )


def load_weights():
    if os.path.isfile(WEIGHTS_PATH):
        with open(WEIGHTS_PATH) as f:
            return json.load(f)
    return fsrs.DEFAULT_W


def new_quota(conn, new_per_day=NEW_PER_DAY):
    """How many never-reviewed words may still be introduced today."""
    with conn.cursor() as cur:
        cur.execute(
            """SELECT count(*) FROM (
                 SELECT 1 FROM review_log_t GROUP BY word_id
                 HAVING min(reviewed_at)::date = CURRENT_DATE) t"""
        )
        return max(0, new_per_day - cur.fetchone()[0])


def due_cards(conn, lang=None, limit=50, new_per_day=NEW_PER_DAY):
    """Words to review now: past due first (oldest date first), then up to
    today's remaining quota of new words (most recently added first)."""
    lang_sql = "AND v.lang = %s" if lang else ""
    lang_arg = [lang] if lang else []
    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT v.id, v.word, v.lang, l.next_review_date, l.stability
                FROM voc_t v JOIN learning_t l ON l.word_id = v.id
                WHERE l.next_review_date <= CURRENT_DATE {lang_sql}
                ORDER BY l.next_review_date, v.id
                LIMIT %s""",
            [*lang_arg, limit],
        )
        cards = cur.fetchall()
        room = min(limit - len(cards), new_quota(conn, new_per_day))
        if room > 0:
            cur.execute(
                f"""SELECT v.id, v.word, v.lang, NULL::date, NULL::real
                    FROM voc_t v LEFT JOIN learning_t l ON l.word_id = v.id
                    WHERE l.word_id IS NULL {lang_sql}
                    ORDER BY v.created_at DESC, v.id
                    LIMIT %s""",
                [*lang_arg, room],
            )
            cards += cur.fetchall()
    return cards


def _load_card(cur, word_id, now):
    """-> (card dict for fsrs.review, elapsed days, stability before)."""
    cur.execute(
        "SELECT difficulty, stability, state, last_review_at FROM learning_t WHERE word_id = %s",
        (word_id,),
    )
    row = cur.fetchone()
    if row and row[1]:
        d0, s0, state0, last = row
        elapsed = max(0, (now - last).days) if last else 0
        return {"difficulty": d0, "stability": s0, "state": state0}, elapsed, s0
    return {}, 0, None


def preview(conn, word_id, request_retention=0.9, now=None):
    """{rating: days until next review}, without writing anything."""
    now = now or datetime.now(timezone.utc)
    w = load_weights()
    with conn.cursor() as cur:
        card, elapsed, _ = _load_card(cur, word_id, now)
    return {
        r: fsrs.review(card, r, elapsed, w=w, request_retention=request_retention)[
            "interval"
        ]
        for r in (1, 2, 3, 4)
    }


def apply_review(conn, word_id, rating, request_retention=0.9, now=None):
    """Score one review and persist: learning_t (state) + review_log_t (history)."""
    now = now or datetime.now(timezone.utc)
    w = load_weights()
    with conn.cursor() as cur:
        card, elapsed, s0 = _load_card(cur, word_id, now)
        out = fsrs.review(
            card, rating, elapsed, w=w, request_retention=request_retention
        )
        next_date = now.date() + timedelta(days=out["interval"])

        cur.execute(
            """
            INSERT INTO learning_t (word_id, difficulty, stability, state,
                                    next_review_date, last_review_at, updated_time)
            VALUES (%s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (word_id) DO UPDATE SET
                difficulty       = EXCLUDED.difficulty,
                stability        = EXCLUDED.stability,
                state            = EXCLUDED.state,
                next_review_date = EXCLUDED.next_review_date,
                last_review_at   = EXCLUDED.last_review_at,
                updated_time     = NOW()
            """,
            (
                word_id,
                out["difficulty"],
                out["stability"],
                out["state"],
                next_date,
                now,
            ),
        )
        cur.execute(
            """INSERT INTO review_log_t (word_id, rating, elapsed_days, stability_before, reviewed_at)
               VALUES (%s, %s, %s, %s, %s)""",
            (word_id, rating, elapsed, s0, now),
        )
    conn.commit()
    return out


def load_sequences(conn):
    """Per-card review history in order -> [[(rating, elapsed_days), ...], ...]."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT word_id, rating, elapsed_days FROM review_log_t ORDER BY word_id, reviewed_at"
        )
        rows = cur.fetchall()
    seqs, cur_id, cur_seq = [], None, []
    for wid, rating, elapsed in rows:
        if wid != cur_id:
            if cur_seq:
                seqs.append(cur_seq)
            cur_id, cur_seq = wid, []
        cur_seq.append((rating, elapsed))
    if cur_seq:
        seqs.append(cur_seq)
    return seqs


def train(conn, save=True):
    """Fit weights on your review history, save to weights.json. Returns (w, loss)."""
    seqs = load_sequences(conn)
    total = sum(len(s) for s in seqs)
    if total < 1000:
        print(
            f"WARN: only {total} reviews logged; FSRS wants ~1000+ before the fit is trustworthy."
        )
    w, loss = fsrs.optimize(seqs)
    if save:
        with open(WEIGHTS_PATH, "w") as f:
            json.dump(w, f)
    return w, loss
