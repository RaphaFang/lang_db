-- Qwen 語意向量（單字＋定義，1024 維）。舊的 e5 欄位 embedding 保留不動，方便比較或退回。
-- 執行身分：table owner (fangsiyu)。新欄位自動沿用 voc_t 現有 grant。
-- 加完欄位後補算：python3 -m widget_srs.embed --backfill
--
-- 1024 維在 vector 型別的索引上限（2000 維）內，破萬筆時可再加：
--   CREATE INDEX ON voc_t USING hnsw (embedding_qwen vector_cosine_ops);

ALTER TABLE voc_t ADD COLUMN IF NOT EXISTS embedding_qwen vector(1024);
