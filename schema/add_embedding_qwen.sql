-- Qwen semantic vectors (word + definition, 1024 dimensions). The old e5 column "embedding" stays for comparison or rollback.
-- Run as the table owner (fangsiyu). New columns inherit the existing grants on voc_t.
-- Then compute the vectors: python3 -m widget_srs.embed --backfill
--
-- 1024 is within the 2000-dimension index limit of the vector type; past ~10,000 rows, add:
--   CREATE INDEX ON voc_t USING hnsw (embedding_qwen vector_cosine_ops);

ALTER TABLE voc_t ADD COLUMN IF NOT EXISTS embedding_qwen vector(1024);
