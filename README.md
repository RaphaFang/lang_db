# lang_db

A personal vocabulary trainer backed by Postgres. You feed it words; it stores
definitions, example sentences, and semantic vectors, then schedules reviews
with spaced repetition and gives you active writing practice.

<br>
<br>

## Architecture

One Postgres database (`lang`), one Python package (`widget_srs/`), and a
Streamlit UI on top (`app.py` plus one file per page in `ui/`). Both models are Qwen, run locally by Ollama.

**Tables** (`schema/*.sql`):

| table          | holds                                                                                          |
| -------------- | ---------------------------------------------------------------------------------------------- |
| `voc_t`        | the words: definition, pronunciation, sentences, synonyms/antonyms, and a pgvector `embedding_qwen` |
| `learning_t`   | per-word FSRS state (difficulty, stability, next review date)                                  |
| `review_log_t` | every review, used to retrain the scheduler                                                    |
| `group_t`      | word groupings                                                                                 |

**Code** (`widget_srs/`):

| module                  | does                                                        |
| ----------------------- | ----------------------------------------------------------- |
| `llm.py`                | the text model: local Qwen by default, Claude API optional  |
| `add_words.py`          | import words → cards from the command line                  |
| `paste_import.py`       | same import, using a web LLM subscription (copy/paste)      |
| `jobs.py`               | background worker for the UI: card drafts and embeddings    |
| `models.py`             | which Ollama models are in memory, and releasing them       |
| `embed.py`              | compute embeddings and find semantically similar words      |
| `fsrs.py` / `review.py` | FSRS-5 scheduler and its database glue                      |
| `run_review.py`         | the daily review session (passive recall)                   |
| `practice.py`           | active practice: write sentences/paragraphs from a word set |
| `drill.py`              | cloze and dictation: blanks, answer checking, counters      |
| `coach.py`              | Qwen-written material: word comparisons and short readings  |
| `speech.py`             | English audio from the macOS `say` command                  |
| `store.py`              | small JSON files in `data/`: settings, comparisons, readings |

**Semantic model.** Each word is embedded together with its definition by
`qwen3-embedding:8b-fp16`, shortened to 1024 dimensions. A vector depends only on
the word, its definition and the model, so it's computed once and frozen. Similar
words aren't stored; `embed.similar()` queries the whole table live by cosine
distance (`<=>`). On this word list, 84% of the known synonyms land in a word's top 5,
against 18% for the previous model (`multilingual-e5-small`, word only). After
changing a definition or `LANG_EMBED_MODEL`, set `embedding_qwen` to NULL and re-run
`python3 -m widget_srs.embed --backfill`. The old vectors are still in `embedding`.

**Daily queue.** Overdue words come first, then up to 10 new words a day
(`NEW_PER_DAY` in `review.py`), most recently added first.

Two inbox files at the repo root feed the importers: `words.txt` (words you
want to learn, one per line) and `paste.json` (where you drop a web model's
reply). Both are gitignored.

<br>
<br>

## Usage

### Setup (once)

1. Postgres running locally with a `lang` database and the `pgvector` extension.
2. Create the tables: run each file in `schema/`.
3. Install deps: `pip install streamlit ollama psycopg pydantic numpy scipy`
4. Install [Ollama](https://ollama.com) with the models `qwen3.8:27b` and `qwen3-embedding:8b-fp16`
5. Environment variables:
   - `PSQL_USER`, `DB_PASSWORD` — database login (always)
   - `LANG_LLM_MODEL`, `LANG_EMBED_MODEL` — optional, other Ollama models. A
     `claude-…` text model uses the Claude API (`pip install anthropic`, `ANTHROPIC_API_KEY`)
   - `LANG_DB` — optional, another database name (handy for testing)

<br>
<br>

### The app

```bash
streamlit run app.py      # http://localhost:8510
```

- **Today** — what is due, a suggested order, review history, words you keep missing.
- **Review** — reveal with Space, rate with 1–4, skip with S, hear it with P.
- **Fill in the blank** — see the definition and an example with the word blanked out, type the word.
- **Dictation** — hear a word or a whole sentence and type it; sentences are checked word by word.
- **Similar words** — the closest words in your list, compared by Qwen, with a short quiz.
- **Reading** — Qwen writes a short text using words that are due, with translation,
  audio and three questions.
- **Writing practice** — write with a group of related words; the local Qwen grades it.
  "Show grading prompt" shows exactly what is sent; the wording is `SYSTEM_GRADE` in `practice.py`.
- **Add words** — two steps, one button each: Qwen writes the cards (edit and save them
  under Cards), then the embedding model computes vectors for the saved words
  (under Vectors, with each word's nearest neighbours). Unsaved cards are kept in
  `drafts.json`.
- **Library** — search, edit and delete saved words. Changing a word or its definition
  clears its vector; run Compute vectors afterwards.
- **Waiting animation** — preview the seven waiting animations and pick one.

Fill in the blank, Dictation and Reading count into `learning_t` (`writing_count`,
`listening_count`, `reading_count`, and `failure_count` for misses). A miss in Fill in
the blank or Dictation also moves the next review up to tomorrow, unless it is due
sooner. The FSRS difficulty and stability only change in Review. Words you have not
reviewed yet are not counted.

The two models take about 20 GB each once loaded, so only one stays in memory:
starting a step unloads the other step's model, and Release model unloads one by hand.
Ollama also drops a model after 5 idle minutes. The lights at the bottom left show
what is loaded, checked every 15 seconds; the check only reads Ollama's list and
never loads a model.

The interface and messages are in English. Definitions, translations and Qwen's
explanations are in Traditional Chinese.

Everything below is the command-line version of the same thing.

<br>
<br>

### Add words

Put new words in `words.txt`, one per line, then either:

```bash
python3 -m widget_srs.add_words          # via the local model (automatic)
```

or, using your web subscription:

```bash
python3 -m widget_srs.paste_import --prompt   # prints a prompt to paste into the web model
                                              #   ... paste the model's JSON reply into paste.json ...
python3 -m widget_srs.paste_import            # imports it
```

Either way, words already in `voc_t` are skipped and `words.txt` is cleared on success.

<br>
<br>

### Review (passive recall)

```bash
python3 -m widget_srs.run_review [lang] [limit]
```

Shows each due word; you rate it 1–4 (Again/Hard/Good/Easy) and FSRS schedules
the next review.

<br>
<br>

### Practice (active production)

```bash
python3 -m widget_srs.practice [lang]
```

Pulls 10 semantically related words, you write one sentence per word or a short
paragraph using all of them, and it prints a grading prompt to paste into a web
model for feedback.
