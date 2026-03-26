import json
import boto3
import uuid
import io
import math
import time
from datetime import datetime

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

# ─────────────────────────────────────────────
# CONFIGURATION
# ─────────────────────────────────────────────
BUCKET_NAME     = 'team3-aggieintel-datalake'          # Your S3 bucket
PARQUET_PREFIX  = 'parquet-vectors/'
DYNAMODB_TABLE  = 'InterviewBriefs'
BEDROCK_REGION  = 'us-west-2'
EMBED_MODEL_ID  = 'amazon.titan-embed-text-v1'
LLM_MODEL_ID    = 'anthropic.claude-3-haiku-20240307-v1:0'

# ─────────────────────────────────────────────
# AWS Clients (all in us-west-2)
# ─────────────────────────────────────────────
s3         = boto3.client('s3',              region_name=BEDROCK_REGION)
bedrock    = boto3.client('bedrock-runtime', region_name=BEDROCK_REGION)
comprehend = boto3.client('comprehend',      region_name=BEDROCK_REGION)
dynamodb   = boto3.resource('dynamodb',      region_name=BEDROCK_REGION)


# ─────────────────────────────────────────────
# STEP 1 — Ask Bedrock Claude to generate company research
# ─────────────────────────────────────────────
def generate_company_research(company_name: str, additional_context: str = '') -> str:
    """
    Send company name to Claude and get back a rich company profile.
    This text becomes the RAG knowledge base stored in Parquet.
    """
    print(f"  Asking Claude to research: {company_name}")

    research_prompt = f"""You are a professional company research analyst. Provide a comprehensive research profile for the following company that will be used to prepare a job candidate for an interview.

Company: {company_name}
{f"Additional context: {additional_context}" if additional_context else ""}

Please cover ALL of the following sections in detail:

1. COMPANY OVERVIEW
   - What the company does, its core products/services
   - Industry and market position
   - Company size, founding year, headquarters

2. CULTURE & VALUES
   - Core values and mission statement
   - Work environment and employee culture
   - What they look for in candidates

3. RECENT NEWS & PRIORITIES
   - Recent developments, acquisitions, or product launches
   - Current strategic priorities and growth areas
   - Any notable challenges or opportunities

4. INTERVIEW STYLE
   - Known interview process and format
   - Types of questions they typically ask
   - What matters most to their hiring teams

5. COMPETITIVE LANDSCAPE
   - Main competitors
   - How this company differentiates itself
   - Key strengths and weaknesses

6. INSIDER TIPS FOR CANDIDATES
   - What impresses interviewers at this company
   - Common mistakes candidates make
   - Best questions to ask at the end of an interview

Be as specific and detailed as possible. Use concrete facts and examples."""

    body = json.dumps({
        'anthropic_version': 'bedrock-2023-05-31',
        'max_tokens': 2048,
        'messages': [{'role': 'user', 'content': research_prompt}]
    })

    response = bedrock.invoke_model(
        modelId=LLM_MODEL_ID,
        contentType='application/json',
        accept='application/json',
        body=body
    )

    raw  = json.loads(response['body'].read())
    text = raw['content'][0]['text'].strip()
    print(f"  Claude research generated: {len(text)} characters")
    return text


# ─────────────────────────────────────────────
# STEP 2 — Generate Titan embedding for a text chunk
# ─────────────────────────────────────────────
def get_embedding(text: str) -> list:
    body = json.dumps({'inputText': text[:8192]})
    response = bedrock.invoke_model(
        modelId=EMBED_MODEL_ID,
        contentType='application/json',
        accept='application/json',
        body=body
    )
    return json.loads(response['body'].read())['embedding']


# ─────────────────────────────────────────────
# STEP 3 — Chunk text into overlapping windows
# ─────────────────────────────────────────────
def chunk_text(text: str, chunk_size: int = 300, overlap: int = 30) -> list:
    words = text.split()
    if not words:
        return []
    chunks, start = [], 0
    while start < len(words):
        end = min(start + chunk_size, len(words))
        chunks.append(' '.join(words[start:end]))
        start += chunk_size - overlap
    return chunks


# ─────────────────────────────────────────────
# STEP 4 — Embed each chunk → build Parquet DataFrame
# ─────────────────────────────────────────────
def build_parquet_store(chunks: list, source_label: str) -> pd.DataFrame:
    records = []
    for i, chunk in enumerate(chunks):
        print(f"  Embedding chunk {i+1}/{len(chunks)}...")
        embedding = get_embedding(chunk)
        records.append({
            'chunk_id':   f"{source_label}__chunk_{i}",
            'source_key': source_label,
            'chunk_text': chunk,
            'embedding':  json.dumps(embedding),
        })
    return pd.DataFrame(records)


# ─────────────────────────────────────────────
# STEP 5 — Write Parquet DataFrame to S3
# ─────────────────────────────────────────────
def write_parquet_to_s3(df: pd.DataFrame, brief_id: str) -> str:
    table  = pa.Table.from_pandas(df)
    buffer = io.BytesIO()
    pq.write_table(table, buffer)
    buffer.seek(0)

    parquet_key = f"{PARQUET_PREFIX}{brief_id}.parquet"
    s3.put_object(Bucket=BUCKET_NAME, Key=parquet_key, Body=buffer.getvalue())
    print(f"  Parquet saved → s3://{BUCKET_NAME}/{parquet_key}")
    return parquet_key


# ─────────────────────────────────────────────
# STEP 6 — Cosine similarity (pure Python, no numpy)
# ─────────────────────────────────────────────
def cosine_similarity(vec_a: list, vec_b: list) -> float:
    dot   = sum(a * b for a, b in zip(vec_a, vec_b))
    mag_a = math.sqrt(sum(a ** 2 for a in vec_a))
    mag_b = math.sqrt(sum(b ** 2 for b in vec_b))
    return 0.0 if mag_a == 0 or mag_b == 0 else dot / (mag_a * mag_b)


# ─────────────────────────────────────────────
# STEP 7 — Retrieve top-k most relevant chunks
# ─────────────────────────────────────────────
def retrieve_top_chunks(df: pd.DataFrame, query: str, top_k: int = 5) -> list:
    query_embedding = get_embedding(query)
    scores = []
    for _, row in df.iterrows():
        chunk_embedding = json.loads(row['embedding'])
        score = cosine_similarity(query_embedding, chunk_embedding)
        scores.append((score, row['chunk_text']))
    scores.sort(key=lambda x: x[0], reverse=True)
    return [text for _, text in scores[:top_k]]


# ─────────────────────────────────────────────
# STEP 8 — Interviewer Edge: Comprehend NLP on additional context
# ─────────────────────────────────────────────
def extract_interviewer_intent(additional_context: str) -> dict:
    intent = {'key_phrases': [], 'entities': []}
    if not additional_context or len(additional_context.strip()) < 5:
        return intent
    try:
        kp = comprehend.detect_key_phrases(Text=additional_context[:5000], LanguageCode='en')
        intent['key_phrases'] = [
            p['Text'] for p in kp.get('KeyPhrases', []) if p['Score'] > 0.7
        ]
        ent = comprehend.detect_entities(Text=additional_context[:5000], LanguageCode='en')
        intent['entities'] = [
            {'text': e['Text'], 'type': e['Type']}
            for e in ent.get('Entities', []) if e['Score'] > 0.7
        ]
    except Exception as e:
        print(f"  Comprehend warning (non-fatal): {e}")
    return intent


# ─────────────────────────────────────────────
# STEP 9 — Generate final interview brief with Claude
# ─────────────────────────────────────────────
def generate_interview_brief(
    company_name: str,
    top_chunks: list,
    interviewer_intent: dict,
    additional_context: str
) -> dict:
    context_block = '\n\n'.join(top_chunks)

    intent_block = ''
    if interviewer_intent['key_phrases']:
        intent_block += f"Key themes the interviewer cares about: {', '.join(interviewer_intent['key_phrases'][:5])}\n"
    if interviewer_intent['entities']:
        intent_block += f"Specific topics of interest: {', '.join(e['text'] for e in interviewer_intent['entities'][:5])}\n"

    prompt = f"""You are an elite interview intelligence analyst preparing a candidate for an interview at {company_name}.

COMPANY RESEARCH (retrieved from your knowledge base via semantic search):
{context_block}

INTERVIEWER EDGE — TARGETED FOCUS AREAS (extracted by Amazon Comprehend NLP):
{intent_block if intent_block else "No additional focus specified."}

ADDITIONAL CONTEXT FROM CANDIDATE:
{additional_context if additional_context else "None provided."}

Using the research above, generate a precise, actionable interview brief as valid JSON:
{{
  "company_snapshot": "2-3 sentence summary of the company's current position, culture, and priorities",
  "key_talking_points": ["3-5 specific points the candidate should proactively raise"],
  "likely_interview_questions": ["4-6 questions this company is likely to ask"],
  "interviewer_edge": "1-2 sentences on the specific insight that will impress THIS interviewer based on detected intent",
  "red_flags_to_avoid": ["2-3 things the candidate should NOT say or do"],
  "closing_question_to_ask": "The single best question for the candidate to ask at the end"
}}

Respond ONLY with valid JSON. No preamble, no markdown fences."""

    body = json.dumps({
        'anthropic_version': 'bedrock-2023-05-31',
        'max_tokens': 1024,
        'messages': [{'role': 'user', 'content': prompt}]
    })

    response = bedrock.invoke_model(
        modelId=LLM_MODEL_ID,
        contentType='application/json',
        accept='application/json',
        body=body
    )

    raw  = json.loads(response['body'].read())
    text = raw['content'][0]['text'].strip()

    # Strip markdown fences if Claude adds them
    if text.startswith('```'):
        text = text.split('```')[1]
        if text.startswith('json'):
            text = text[4:]

    return json.loads(text.strip())


# ─────────────────────────────────────────────
# STEP 10 — Save brief to DynamoDB
# ─────────────────────────────────────────────
def save_to_dynamodb(brief_id: str, company_name: str, brief: dict, parquet_key: str):
    table = dynamodb.Table(DYNAMODB_TABLE)
    table.put_item(Item={
        'brief_id': brief_id,
        'company_name': company_name,
        'brief':        json.dumps(brief),
        'parquet_key':  parquet_key,
        'created_at':   datetime.utcnow().isoformat(),
        'source':       'bedrock_research',
    })
    print(f"  DynamoDB saved → brief_id={brief_id}")


# ─────────────────────────────────────────────
# LAMBDA ENTRYPOINT
# ─────────────────────────────────────────────
def lambda_handler(event, context):
    """
    Expected test payload:
    {
        "company_name":       "Google",
        "additional_context": "Focus on leadership and machine learning roles"
    }

    Flow:
      company_name → Claude (research) → chunk → embed (Titan) → Parquet → S3
                   → semantic search → Claude (brief) → DynamoDB → response
    """
    try:
        # ── Parse input ───────────────────────────────────────────────────
        body = json.loads(event['body']) if isinstance(event.get('body'), str) else event

        company_name       = body.get('company_name', '').strip()
        additional_context = body.get('additional_context', '')

        if not company_name:
            return _response(400, {'error': 'company_name is required'})

        brief_id = str(uuid.uuid4())
        print(f"[START] brief_id={brief_id} | company={company_name}")

        # ── STEP 1: Send company name to Bedrock → get research text ──────
        print("[1/6] Generating company research with Claude (Bedrock)...")
        research_text = generate_company_research(company_name, additional_context)

        # ── STEP 2: Chunk the research text ──────────────────────────────
        print("[2/6] Chunking research text...")
        chunks = chunk_text(research_text)
        print(f"  {len(chunks)} chunks created")

        # ── STEP 3: Embed chunks → build Parquet DataFrame ────────────────
        print("[3/6] Embedding chunks with Titan → building Parquet store...")
        source_label = f"bedrock_research__{company_name.replace(' ', '_')}"
        df = build_parquet_store(chunks, source_label)
        print(f"  DataFrame: {df.shape[0]} rows")

        # ── STEP 4: Write Parquet to S3 ───────────────────────────────────
        print("[4/6] Writing Parquet file to S3...")
        parquet_key = write_parquet_to_s3(df, brief_id)

        # ── STEP 5: Semantic search → retrieve top relevant chunks ────────
        print("[5/6] Retrieving top chunks via semantic search...")
        query      = f"{company_name} interview preparation culture values {additional_context}"
        top_chunks = retrieve_top_chunks(df, query, top_k=5)

        # ── STEP 5b: Comprehend Interviewer Edge NLP ──────────────────────
        print("[5b/6] Running Comprehend Interviewer Edge NLP...")
        interviewer_intent = extract_interviewer_intent(additional_context)
        print(f"  Key phrases: {interviewer_intent['key_phrases']}")

        # ── STEP 6: Generate final interview brief with Claude ────────────
        print("[6/6] Generating final interview brief with Claude (Bedrock)...")
        brief = generate_interview_brief(
            company_name, top_chunks, interviewer_intent, additional_context
        )

        # ── STEP 7: Persist to DynamoDB ───────────────────────────────────
        save_to_dynamodb(brief_id, company_name, brief, parquet_key)

        print(f"[DONE] Pipeline complete — brief_id={brief_id}")

        return _response(200, {
            'brief_id': brief_id,
            'company_name': company_name,
            'parquet_key': parquet_key,
            'brief': brief,
        })

    except json.JSONDecodeError as e:
        print(f"[ERROR] JSON parse failed: {e}")
        return _response(500, {'error': f'Failed to parse Claude response as JSON: {str(e)}'})
    except Exception as e:
        import traceback
        print(f"[ERROR] {traceback.format_exc()}")
        return _response(500, {'error': str(e)})


def _response(status_code: int, body: dict) -> dict:
    return {
        'statusCode': status_code,
        'headers': {
            'Content-Type':                 'application/json',
            'Access-Control-Allow-Origin':  '*',
            'Access-Control-Allow-Headers': '*',
            'Access-Control-Allow-Methods': 'POST, OPTIONS',
        },
        'body': json.dumps(body),
    }