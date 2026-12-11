# ADR 0005 – Semantic memory: local static embeddings, vectors in JSON

Status: accepted (2026-12-11, AURIX 0.3.0)

## Context
Keyword search misses memories phrased differently or in another language ("wanneer is mama jarig" vs. a
Gurmukhi note about the mother's birthday). The owner uses Dutch, English and Punjabi (Gurmukhi and Romanized).
Memory content is personal and should not be sent to a third party just to be indexed. The laptop has no GPU.

## Options measured (13 queries in nl/en/pa incl. cross-language and Romanized Punjabi, 7 memories, 5 unrelated queries)
| Model (via fastembed, ONNX/CPU) | Top-1 correct | Correct similarity (min/median) | Unrelated max | Size |
|---|---|---|---|---|
| minishlab/potion-multilingual-128M (static, 101 languages) | 13/13 | 0.22 / 0.36 | 0.19 | ~0.5 GB |
| paraphrase-multilingual-MiniLM-L12-v2 (~50 languages, no Punjabi) | 12/13 | 0.24 / 0.49 | 0.53 | ~0.2 GB |

multilingual-e5-large (~2.2 GB) was not considered: too heavy for an always-on laptop process.

## Decision
* Use `minishlab/potion-multilingual-128M` through `fastembed`, as an optional extra (`pip install -e ".[semantic]"`).
  It separates relevant from unrelated memories cleanly, handles all three languages, and embeds in well under a
  millisecond per text on CPU. Default threshold `AURIX_MEMORY_MIN_SIMILARITY=0.25`.
* Hybrid ranking: similarity + 0.2 per matching keyword (+ a small confidence term). Without the model (not
  installed, still downloading, or failed) search is keyword-only, and the status page says which mode is active.
* Vectors are stored normalized as JSON arrays in `memory_items.embedding`, with `embedding_model`; similarity is
  computed in Python. This works identically on SQLite and PostgreSQL and needs no extension. A model change
  re-indexes automatically at startup (items whose `embedding_model` differs are re-embedded).

## Consequences
* Fine for thousands of memories (a scan per search). If memory grows to tens of thousands of items, move vectors
  to pgvector with an index; the service interface does not change.
* First start downloads the model once (~0.5 GB) into `AURIX_EMBEDDING_CACHE_DIR`; until then keyword search works.
* The 13-query evaluation is small; quality is re-checked by `test_real_multilingual_model` when the model is present.
