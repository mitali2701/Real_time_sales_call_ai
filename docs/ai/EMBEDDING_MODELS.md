# CONVORA AI — Embedding Models, Index Architecture & Calibration (`CNV-020`)

## Approved Embedding Model

| Property | Value |
|---|---|
| Model | `BAAI/bge-m3` (`bge-m3`) |
| Licence | MIT |
| Dimensions | `1024` (`vector(1024)`) |
| Runtime Provider | Local Ollama (`/api/embed`, `OLLAMA_BASE_URL`) in staging/production; `LocalDeterministicEmbeddingAdapter` in offline/test CI |
| Distance Metric | Cosine similarity (`vector_cosine_ops` on `HNSW`, `m=16`, `ef_construction=64`) |

## Hybrid Retrieval & Relevance Gate

1. **Vector Top-20 (`document_chunks.embedding`):** Queries pgvector HNSW using `cosine_distance` scoped strictly to `org_id`, `is_active = true`, and optional `kind`, `branch_id`, and `language` filters. When `pgvector >= 0.8` is detected, `SET LOCAL hnsw.iterative_scan = 'relaxed_order'` is applied inside a savepoint so filtered searches widen candidates safely.
2. **Full-Text Top-20 (`document_chunks.tsv`):** Queries PostgreSQL `GENERATED ALWAYS AS (to_tsvector('english', content)) STORED` indexed via GIN using `websearch_to_tsquery('english', ...)` and `ts_rank_cd(...)`.
3. **Reciprocal Rank Fusion (RRF):** Combines both top-20 lists with $k = 60$:
   $$\text{RRF}(d) = \sum_{r \in \{\text{vec}, \text{fts}\}} \frac{1}{60 + \text{rank}_r(d)}$$
4. **Calibrated Abstention Gate (`rag_min_signal_threshold = 0.24`):** Evaluated on the synthetic 200-pair multi-industry corpus (`apps/api/tests/fixtures/rag_eval/corpus_eval.json`: 10 templates x 20 pairs including 50 unanswerable and 30 prompt-injection probes). Candidates below threshold are filtered out; if zero candidates pass, search abstains (`abstained = true`, `hits = []`, `"Not found in your knowledge base."`).
5. **Untrusted Data Tagging:** Returned chunks carry `untrusted_data = true` so downstream prompt assemblers (`CNV-023+`) never execute instructions embedded inside indexed documents.
