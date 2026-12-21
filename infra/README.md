# Deploying Sahaya to AWS (not in use)

> Sahaya now deploys to Render; see [docs/deploy-render.md](../docs/deploy-render.md).
> These templates are kept for reference, and the AWS deploy workflow only runs
> when started by hand.

Target cost: under ₹1,500 (about $18) a month, mostly free tier.

```
Browser ──> api  (Lambda function URL, FastAPI)  ──> LLM API (Gemini or Groq)
                 │                                ──> Postgres + pgvector (managed, TLS)
                 └─> mcp (Lambda function URL, MCP Streamable HTTP) ──> S3 live/ caches
```

## Why Lambda, not App Runner or Fargate

The plan names App Runner, with ECS Fargate as the fallback. App Runner has
been in maintenance mode since March 2026 (cfn-lint warning W3697), and
Fargate needs either an Application Load Balancer or a NAT gateway for a
stable public URL, each of which costs more per month than the whole budget.
Lambda container functions with function URLs run the *same images* as
`docker compose`, cost nothing when idle, and still give you ECR, IAM,
CloudWatch and S3 experience. The trade-off is cold starts (a few seconds on
the first request after idle), which is acceptable for the phase 1 demo and
is something to measure in phase 3's latency work.

## Postgres

No VPC means no private RDS instance. Use a managed Postgres that supports
pgvector and TLS on its free tier (check the current offers of Neon,
Supabase or similar; RDS works too if you later add a VPC). Then:

```bash
DATABASE_URL='postgresql://...?...sslmode=require' uv run python -m api.db.migrate
DATABASE_URL='postgresql://...' EMBEDDING_PROVIDER=hf_api HF_TOKEN=... uv run python -m api.rag.ingest
```

Ingest with the same embedding model the API uses (BGE-M3 either way; local
and HF-hosted vectors are interchangeable).

## One-time setup

1. **Budget and MFA first.** Turn on MFA for the root user. `app.yaml`
   creates a $10 monthly budget alert when you pass `AlarmEmail`.

2. **GitHub OIDC provider** (once per account):

   ```bash
   aws iam create-open-id-connect-provider \
     --url https://token.actions.githubusercontent.com \
     --client-id-list sts.amazonaws.com
   ```

3. **Secrets** as SSM SecureString parameters (type them; never commit them):

   ```bash
   # Core secrets:
   aws ssm put-parameter --name /sahaya/database-url   --type SecureString --value '...'
   aws ssm put-parameter --name /sahaya/hf-token       --type SecureString --value '...'
   aws ssm put-parameter --name /sahaya/gemini-api-key --type SecureString --value '...'
   # or /sahaya/groq-api-key with LlmProvider=groq

   # Optional Phase 2 secrets (pass EnableNeo4j=true and/or EnablePhase2Secrets=true):
   aws ssm put-parameter --name /sahaya/neo4j-uri      --type SecureString --value '...'
   aws ssm put-parameter --name /sahaya/neo4j-user     --type SecureString --value 'neo4j'
   aws ssm put-parameter --name /sahaya/neo4j-password --type SecureString --value '...'
   aws ssm put-parameter --name /sahaya/memory-secret  --type SecureString --value '...'
   aws ssm put-parameter --name /sahaya/bot-secret     --type SecureString --value '...'
   aws ssm put-parameter --name /sahaya/ingest-secret  --type SecureString --value '...'
   ```

4. **Registries and CI role:**

   ```bash
   aws cloudformation deploy --stack-name sahaya-ecr \
     --template-file infra/cloudformation/ecr.yaml --capabilities CAPABILITY_IAM \
     --parameter-overrides GitHubRepository=<owner>/sahaya \
       GitHubOidcProviderArn=arn:aws:iam::<account>:oidc-provider/token.actions.githubusercontent.com
   ```

   In the GitHub repository settings set the secret `AWS_PUSH_ROLE_ARN` and
   the variables `AWS_REGION`, `ECR_API_REPOSITORY_URI`,
   `ECR_MCP_REPOSITORY_URI` from the stack outputs.

5. **First images.** Build and push both images once by hand (the deploy
   workflow's "Build and push" step shows the commands), because the
   functions in the next step need an image to exist.

6. **App stack:**

   ```bash
   aws cloudformation deploy --stack-name sahaya-app \
     --template-file infra/cloudformation/app.yaml --capabilities CAPABILITY_IAM \
     --parameter-overrides ApiRepositoryUri=... McpRepositoryUri=... \
       WebOrigin=https://<your-web-host> AlarmEmail=<you@example.org>
   ```

   Confirm the SNS subscription email. `ApiUrl` in the outputs is the live
   API; put it in the web app's `NEXT_PUBLIC_API_URL`.

7. **Later deploys:** run the `deploy` workflow. It pushes `:<sha>` and
   `:latest` and points both functions at the new SHA. Roll back by running
   `aws lambda update-function-code --image-uri <repo>:<older-sha>`.

## Validate template changes

```bash
uvx cfn-lint infra/cloudformation/*.yaml
```

## Observability

- Logs: `/aws/lambda/sahaya-app-api` and `/aws/lambda/sahaya-app-mcp`,
  30-day retention.
- Alarm: API 5xx rate above 5% for two 5-minute periods, to the SNS topic.
- Each `/ask` response includes `timings_ms` per stage; log them when you
  start measuring latency.

## Shutting things down

Idle Lambda functions cost nothing. The S3 bucket and ECR repositories are
retained on stack deletion on purpose (they hold data and images); delete
them by hand if you are done with the project.
