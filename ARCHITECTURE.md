# Architecture — Aggie Interview Intelligence

## Overview

Aggie Interview Intelligence is a serverless RAG (Retrieval-Augmented Generation) pipeline that dynamically generates company-specific interview briefs using Amazon Bedrock.

## Pipeline Walkthrough

### Step 1 — Company Research Generation (Claude 3 Haiku)
The Lambda receives `company_name` and `additional_context`. It calls Amazon Bedrock with a structured prompt to generate a ~2,000-word comprehensive research profile covering company overview, culture, recent news, interview style, competitive landscape, and insider tips.

### Step 2 — Text Chunking
The research text is split into overlapping word windows (chunk size = 300 words, overlap = 30 words). This ensures semantic coherence at chunk boundaries when retrieving with embeddings.

### Step 3 — Titan Embeddings (Vector Store Build)
Each chunk is passed to Amazon Titan Embed Text v1, which returns a 1,536-dimension float vector. Embeddings are stored alongside their source text in a Pandas DataFrame in memory.

### Step 4 — Parquet Persistence (S3)
The DataFrame is serialized to Apache Parquet format using PyArrow and uploaded to S3 under `parquet-vectors/<brief_id>.parquet`. This acts as a lightweight, portable vector store that can be retrieved and searched in future sessions.

### Step 5 — Semantic Search (Cosine Similarity)
A retrieval query is built from the company name and context. The query is embedded with Titan and compared to all chunk embeddings using cosine similarity (pure Python, no numpy dependency). The top 5 most relevant chunks are returned as context for the brief.

### Step 5b — Amazon Comprehend (Interviewer Edge NLP)
If the user provides additional context, Amazon Comprehend runs key phrase detection and entity recognition on the text. This extracts the specific topics, roles, or themes the interviewer cares about, which feeds into the **Interviewer Edge** field of the brief.

### Step 6 — Brief Generation (Claude 3 Haiku)
A second Bedrock call combines:
- Top-k retrieved chunks (company knowledge base)
- Comprehend-extracted key phrases and entities
- Original user context

Claude responds with a structured JSON brief containing 6 fields.

### Step 7 — DynamoDB Persistence
The brief, metadata, and parquet key are saved to DynamoDB for future retrieval and analytics.

---

## AWS Service Map

| Service | Role | Configuration |
|---|---|---|
| Bedrock (Claude 3 Haiku) | Research generation + brief generation | `max_tokens: 2048 / 1024` |
| Bedrock (Titan Embed v1) | Chunk vectorization | 8192 token input limit |
| S3 | Parquet vector store | `parquet-vectors/` prefix |
| DynamoDB | Brief + metadata persistence | PAY_PER_REQUEST, hash key = `brief_id` |
| Comprehend | NLP — key phrases + entities | Confidence threshold: 0.7 |
| Lambda | RAG pipeline execution | 512 MB, 300s timeout |
| API Gateway | REST endpoint (HTTP API v2) | POST /analyze, CORS * |
| Amplify | Static frontend hosting | Direct deploy (no build step) |

---

## Design Decisions

### Why Parquet on S3 instead of a vector DB?
For a hackathon prototype, Parquet on S3 avoids the operational overhead of standing up OpenSearch or Pinecone while still demonstrating the full RAG pattern. The tradeoff is that every request rebuilds and re-searches the vector store in memory (no persistence across requests), which is acceptable at demo scale.

### Why Claude 3 Haiku?
Haiku offers the best latency/cost tradeoff for structured JSON generation at hackathon scale. The two-call pattern (research generation → brief generation) keeps each call focused.

### Why cosine similarity in pure Python?
Lambda's ephemeral nature and the relatively small number of chunks (typically 10–20 per company) make a full-scan cosine search fast enough (~50ms) without needing numpy or a vector DB.

### Frontend: No build step
The frontend uses a single `index.html` + `app.js` pair with no bundler or framework. This allows direct drag-and-drop deployment to AWS Amplify and eliminates CI/CD complexity for a hackathon setting.

---

## Lambda Execution Timeline (typical)

| Step | Approximate Duration |
|---|---|
| Claude research generation | 8–15s |
| Chunk + embed (10–20 calls to Titan) | 15–30s |
| S3 Parquet write | 0.5s |
| Semantic search | <0.1s |
| Comprehend NLP | 0.2s |
| Claude brief generation | 3–6s |
| DynamoDB write | 0.1s |
| **Total** | **~30–55s** |

Lambda timeout is set to 300s (5 min) to accommodate worst-case Bedrock latency.
