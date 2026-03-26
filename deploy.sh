#!/usr/bin/env bash
# deploy.sh — One-shot AWS deployment for Aggie Interview Intelligence
# Usage: ./deploy.sh [--region us-west-2] [--account-id 123456789012]
# Prerequisites: AWS CLI configured, Python 3.11+, zip

set -euo pipefail

# ─── CONFIG ─────────────────────────────────────────────────────────────
REGION="${REGION:-us-west-2}"
ACCOUNT_ID="${ACCOUNT_ID:-$(aws sts get-caller-identity --query Account --output text)}"
FUNCTION_NAME="aggie-interview-intelligence"
ROLE_NAME="aggie-interview-lambda-role"
POLICY_NAME="aggie-interview-lambda-policy"
BUCKET_NAME="team3-aggieintel-datalake"
DYNAMODB_TABLE="InterviewBriefs"
API_NAME="aggie-interview-api"
LAMBDA_TIMEOUT=300   # 5 minutes — RAG pipeline takes time
LAMBDA_MEMORY=512

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  Aggie Interview Intelligence — AWS Deploy"
echo "  Region: $REGION | Account: $ACCOUNT_ID"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# ─── 1. S3 BUCKET ────────────────────────────────────────────────────────
echo ""
echo "[1/7] Creating S3 bucket: $BUCKET_NAME"
if aws s3api head-bucket --bucket "$BUCKET_NAME" 2>/dev/null; then
  echo "  ✓ Bucket already exists"
else
  aws s3api create-bucket \
    --bucket "$BUCKET_NAME" \
    --region "$REGION" \
    --create-bucket-configuration LocationConstraint="$REGION"
  echo "  ✓ Bucket created"
fi

# ─── 2. DYNAMODB TABLE ───────────────────────────────────────────────────
echo ""
echo "[2/7] Creating DynamoDB table: $DYNAMODB_TABLE"
if aws dynamodb describe-table --table-name "$DYNAMODB_TABLE" --region "$REGION" 2>/dev/null; then
  echo "  ✓ Table already exists"
else
  aws dynamodb create-table \
    --table-name "$DYNAMODB_TABLE" \
    --attribute-definitions AttributeName=brief_id,AttributeType=S \
    --key-schema AttributeName=brief_id,KeyType=HASH \
    --billing-mode PAY_PER_REQUEST \
    --region "$REGION"
  echo "  ✓ Table created (PAY_PER_REQUEST billing)"
fi

# ─── 3. IAM ROLE ─────────────────────────────────────────────────────────
echo ""
echo "[3/7] Creating IAM role: $ROLE_NAME"
TRUST_POLICY='{
  "Version":"2012-10-17",
  "Statement":[{
    "Effect":"Allow",
    "Principal":{"Service":"lambda.amazonaws.com"},
    "Action":"sts:AssumeRole"
  }]
}'

ROLE_ARN=$(aws iam create-role \
  --role-name "$ROLE_NAME" \
  --assume-role-policy-document "$TRUST_POLICY" \
  --query 'Role.Arn' --output text 2>/dev/null || \
  aws iam get-role --role-name "$ROLE_NAME" --query 'Role.Arn' --output text)

echo "  ✓ Role ARN: $ROLE_ARN"

# Attach inline policy
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
aws iam put-role-policy \
  --role-name "$ROLE_NAME" \
  --policy-name "$POLICY_NAME" \
  --policy-document "file://$SCRIPT_DIR/lambda_policy.json"
echo "  ✓ Policy attached"

echo "  Waiting 10s for IAM role propagation..."
sleep 10

# ─── 4. PACKAGE LAMBDA ───────────────────────────────────────────────────
echo ""
echo "[4/7] Packaging Lambda function"
BACKEND_DIR="$(cd "$SCRIPT_DIR/../backend" && pwd)"
BUILD_DIR="/tmp/aggie-lambda-build"
ZIP_PATH="/tmp/aggie-lambda.zip"

rm -rf "$BUILD_DIR" "$ZIP_PATH"
mkdir -p "$BUILD_DIR"

# Install dependencies into build dir
pip install -r "$BACKEND_DIR/requirements.txt" -t "$BUILD_DIR" --quiet

# Copy handler
cp "$BACKEND_DIR/lambda_function.py" "$BUILD_DIR/"

# Zip
cd "$BUILD_DIR"
zip -r "$ZIP_PATH" . -q
echo "  ✓ Package size: $(du -sh "$ZIP_PATH" | cut -f1)"

# ─── 5. DEPLOY LAMBDA ────────────────────────────────────────────────────
echo ""
echo "[5/7] Deploying Lambda: $FUNCTION_NAME"
if aws lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" 2>/dev/null; then
  aws lambda update-function-code \
    --function-name "$FUNCTION_NAME" \
    --zip-file "fileb://$ZIP_PATH" \
    --region "$REGION" > /dev/null
  aws lambda update-function-configuration \
    --function-name "$FUNCTION_NAME" \
    --timeout "$LAMBDA_TIMEOUT" \
    --memory-size "$LAMBDA_MEMORY" \
    --region "$REGION" > /dev/null
  echo "  ✓ Lambda updated"
else
  aws lambda create-function \
    --function-name "$FUNCTION_NAME" \
    --runtime python3.11 \
    --role "$ROLE_ARN" \
    --handler lambda_function.lambda_handler \
    --zip-file "fileb://$ZIP_PATH" \
    --timeout "$LAMBDA_TIMEOUT" \
    --memory-size "$LAMBDA_MEMORY" \
    --region "$REGION" > /dev/null
  echo "  ✓ Lambda created"
fi

LAMBDA_ARN="arn:aws:lambda:$REGION:$ACCOUNT_ID:function:$FUNCTION_NAME"

# ─── 6. API GATEWAY ──────────────────────────────────────────────────────
echo ""
echo "[6/7] Creating API Gateway: $API_NAME"

# Check if API exists
EXISTING_API=$(aws apigatewayv2 get-apis --region "$REGION" \
  --query "Items[?Name=='$API_NAME'].ApiId" --output text)

if [ -n "$EXISTING_API" ]; then
  API_ID="$EXISTING_API"
  echo "  ✓ API already exists: $API_ID"
else
  API_ID=$(aws apigatewayv2 create-api \
    --name "$API_NAME" \
    --protocol-type HTTP \
    --cors-configuration \
      AllowOrigins='["*"]',AllowMethods='["POST","OPTIONS"]',AllowHeaders='["*"]' \
    --region "$REGION" \
    --query 'ApiId' --output text)
  echo "  ✓ API created: $API_ID"

  # Create Lambda integration
  INTEGRATION_ID=$(aws apigatewayv2 create-integration \
    --api-id "$API_ID" \
    --integration-type AWS_PROXY \
    --integration-uri "$LAMBDA_ARN" \
    --payload-format-version "2.0" \
    --region "$REGION" \
    --query 'IntegrationId' --output text)

  # Create POST /analyze route
  aws apigatewayv2 create-route \
    --api-id "$API_ID" \
    --route-key "POST /analyze" \
    --target "integrations/$INTEGRATION_ID" \
    --region "$REGION" > /dev/null

  # Create default stage with auto-deploy
  aws apigatewayv2 create-stage \
    --api-id "$API_ID" \
    --stage-name '$default' \
    --auto-deploy \
    --region "$REGION" > /dev/null

  # Allow API Gateway to invoke Lambda
  aws lambda add-permission \
    --function-name "$FUNCTION_NAME" \
    --statement-id "apigateway-invoke" \
    --action lambda:InvokeFunction \
    --principal apigateway.amazonaws.com \
    --source-arn "arn:aws:execute-api:$REGION:$ACCOUNT_ID:$API_ID/*" \
    --region "$REGION" > /dev/null
fi

API_ENDPOINT="https://$API_ID.execute-api.$REGION.amazonaws.com/analyze"
echo "  ✓ API Endpoint: $API_ENDPOINT"

# ─── 7. OUTPUT SUMMARY ───────────────────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  ✅  DEPLOY COMPLETE"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "  API Endpoint : $API_ENDPOINT"
echo "  Lambda ARN   : $LAMBDA_ARN"
echo "  S3 Bucket    : s3://$BUCKET_NAME"
echo "  DynamoDB     : $DYNAMODB_TABLE"
echo ""
echo "  Next step: update API_URL in frontend/app.js to:"
echo "  $API_ENDPOINT"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
