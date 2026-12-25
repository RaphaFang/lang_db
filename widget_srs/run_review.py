"""Today's review session. Run:  python3 -m widget_srs.run_review [lang] [limit]

Shows each due word, you rate 1-4, FSRS schedules the next date and logs it.
  1=Again(forgot)  2=Hard  3=Good  4=Easy   (q=quit, Enter=skip)
"""

import sys
from . import review, embed

RATINGS = {"1", "2", "3", "4"}


def main(lang=None, limit=50):
    conn = review.get_conn()
    cards = review.due_cards(conn, lang=lang, limit=limit)
    if not cards:
        print("Nothing to review today 🎉")
        return

    print(f"{len(cards)} words to review today. 1=Again 2=Hard 3=Good 4=Easy, q=quit\n")
    done = 0
    for word_id, word, wlang, *_ in cards:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT definition, sentences, relations FROM voc_t WHERE id=%s",
                (word_id,),
            )
            definition, sentences, relations = cur.fetchone()

        print(f"\n─── {word}  [{wlang}] ───")
        ans = input("  Recall it, then press Enter for the answer… ")
        if ans.strip().lower() == "q":
            break
        print(f"  {definition}")
        for s in sentences or []:
            print(f"    · {s}")
        syn = (relations or {}).get("synonyms") or []
        ant = (relations or {}).get("antonyms") or []
        if syn:
            print("  Synonyms: " + ", ".join(syn))  # LLM 標註
        if ant:
            print("  Antonyms: " + ", ".join(ant))  # LLM 標註（embedding 給不出）
        sims = embed.similar(conn, word_id)  # embedding 現查，跨語言、無標籤
        if sims:
            print("  Similar: " + ", ".join(w for w, _ in sims))

        rating = input("  Your rating (1-4, q=quit, Enter=skip): ").strip().lower()
        if rating == "q":
            break
        if rating not in RATINGS:
            print("  Skipped.")
            continue

        out = review.apply_review(conn, word_id, int(rating))
        done += 1
        print(
            f"  ✓ Next review: +{out['interval']} days  (stability={out['stability']:.1f})"
        )

    print(f"\nReviewed {done} words. Done.")
    conn.close()


if __name__ == "__main__":
    lang = sys.argv[1] if len(sys.argv) > 1 else None
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    main(lang, limit)
