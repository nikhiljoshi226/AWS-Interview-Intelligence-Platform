# 🏆 Aggie Interview Intelligence

> AI-powered interview briefing tool built for the AWS AI Hackathon — Texas A&M University  
> Powered by **Amazon Bedrock (Claude 3 Haiku + Titan Embeddings)**, **S3**, **DynamoDB**, and **Amazon Comprehend**

![AWS Bedrock](https://img.shields.io/badge/AWS-Bedrock-FF9900?logo=amazon-aws&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Lambda](https://img.shields.io/badge/AWS-Lambda-FF9900?logo=aws-lambda&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

---

## 📌 What It Does

Enter a company name and optional context → get an **AI-generated interview intelligence brief** containing:

- 🏢 **Company Snapshot** — concise current positioning & culture
- 🗣️ **Key Talking Points** — what to proactively bring up
- ❓ **Likely Interview Questions** — tailored to that company
- 🎯 **Interviewer Edge** — NLP-extracted insights from your context
- 🚩 **Red Flags to Avoid** — what NOT to say
- 💬 **Closing Question to Ask** — the best question to end with

---

## 🏗️ Architecture

```
User (Browser)
    │
    ▼
AWS Amplify (Frontend: index.html + app.js)
    │  POST /analyze
    ▼
Amazon API Gateway
    │
    ▼
AWS Lambda (lambda_function.py)
    │
    ├─[1]─ Amazon Bedrock (Claude 3 Haiku) ──► Generate company research text
    │
    ├─[2]─ Chunk text into overlapping windows
    │
    ├─[3]─ Amazon Bedrock (Titan Embed v1) ──► Embed each chunk
    │
    ├─[4]─ Amazon S3  ──────────────────────► Save Parquet vector store
    │
    ├─[5]─ Cosine similarity semantic search ► Retrieve top-k chunks
    │
    ├─[5b] Amazon Comprehend ───────────────► NLP on additional context
    │
    ├─[6]─ Amazon Bedrock (Claude 3 Haiku) ──► Generate structured interview brief (JSON)
    │
    └─[7]─ Amazon DynamoDB ─────────────────► Persist brief + metadata
```

---

## 📂 Project Structure

```
aggie-interview-intelligence/
│
├── backend/
│   ├── lambda_function.py      # Main Lambda handler — full RAG pipeline
│   ├── lambda_test.py          # Unit/integration tests for Lambda
│   ├── test2.py                # Additional test scenarios
│   └── requirements.txt        # Python dependencies
│
├── frontend/
│   ├── index.html              # Single-page app UI (no build step)
│   └── app.js                  # Fetch logic + response rendering
│
├── infrastructure/
│   ├── deploy.sh               # One-shot AWS deployment script
│   ├── lambda_policy.json      # IAM policy for Lambda execution role
│   └── api_gateway_cors.json   # API Gateway CORS configuration
│
├── docs/
│   └── ARCHITECTURE.md         # Detailed architecture notes
│
├── .gitignore
├── LICENSE
└── README.md
```

---

## 🚀 Quick Start

### Prerequisites

- AWS Account with access to `us-west-2`
- Amazon Bedrock model access enabled for:
  - `anthropic.claude-3-haiku-20240307-v1:0`
  - `amazon.titan-embed-text-v1`
- AWS CLI configured (`aws configure`)
- Python 3.11+

### 1. Clone the repo

```bash
git clone https://github.com/MaysBusinessSchool/aggie-interview-intelligence.git
cd aggie-interview-intelligence
```

### 2. Deploy the backend

```bash
cd infrastructure
chmod +x deploy.sh
./deploy.sh
```

This script will:
- Create the S3 bucket (`team3-aggieintel-datalake`)
- Create the DynamoDB table (`InterviewBriefs`)
- Package and deploy the Lambda function
- Create the API Gateway endpoint

### 3. Deploy the frontend

Update the `API_URL` in `frontend/app.js` with your API Gateway URL, then deploy `frontend/` to AWS Amplify (drag-and-drop or connect GitHub).

### 4. Test locally

```bash
cd backend
pip install -r requirements.txt
python lambda_test.py
```

---

## ⚙️ Configuration

All configuration is at the top of `backend/lambda_function.py`:

| Variable | Default | Description |
|---|---|---|
| `BUCKET_NAME` | `team3-aggieintel-datalake` | S3 bucket for Parquet vector store |
| `PARQUET_PREFIX` | `parquet-vectors/` | S3 key prefix for Parquet files |
| `DYNAMODB_TABLE` | `InterviewBriefs` | DynamoDB table name |
| `BEDROCK_REGION` | `us-west-2` | AWS region for all services |
| `EMBED_MODEL_ID` | `amazon.titan-embed-text-v1` | Bedrock embedding model |
| `LLM_MODEL_ID` | `anthropic.claude-3-haiku-20240307-v1:0` | Bedrock LLM model |

---

## 🛠️ AWS Services Used

| Service | Purpose |
|---|---|
| **Amazon Bedrock (Claude 3 Haiku)** | Company research generation + brief generation |
| **Amazon Bedrock (Titan Embed v1)** | Text chunk embeddings for semantic search |
| **Amazon S3** | Parquet vector store persistence |
| **Amazon DynamoDB** | Interview brief storage & retrieval |
| **Amazon Comprehend** | NLP key phrase & entity extraction (Interviewer Edge) |
| **AWS Lambda** | Serverless compute for the full RAG pipeline |
| **Amazon API Gateway** | REST API with CORS for the frontend |
| **AWS Amplify** | Static frontend hosting |

---

## 📋 API Reference

**Endpoint:** `POST /analyze`

**Request:**
```json
{
  "company_name": "Google",
  "additional_context": "Focus on ML and leadership roles"
}
```

**Response:**
```json
{
  "brief_id": "uuid-v4",
  "company_name": "Google",
  "parquet_key": "parquet-vectors/<brief_id>.parquet",
  "brief": {
    "company_snapshot": "...",
    "key_talking_points": ["...", "..."],
    "likely_interview_questions": ["...", "..."],
    "interviewer_edge": "...",
    "red_flags_to_avoid": ["...", "..."],
    "closing_question_to_ask": "..."
  }
}
```

---

## 🔒 IAM Permissions Required

The Lambda execution role needs:

```json
{
  "bedrock:InvokeModel",
  "s3:PutObject", "s3:GetObject",
  "dynamodb:PutItem", "dynamodb:GetItem",
  "comprehend:DetectKeyPhrases", "comprehend:DetectEntities",
  "logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"
}
```

See `infrastructure/lambda_policy.json` for the full policy document.

---

## 🤝 Team

Built at **Texas A&M University** for the **AWS AI Hackathon** — Team 3: Aggie Intel

---

## 📄 License

[MIT](LICENSE)
