# Doc Q&A Assistant

An AI assistant that answers questions about your own documents. Upload PDFs, Word files, text
or Markdown, ask a question in plain English, and get an answer grounded in your files, with
the exact passages (and PDF page numbers) it came from.

It's built with **Retrieval-Augmented Generation (RAG)** in Python and shipped with a full DevOps
pipeline: **Git → Jenkins CI/CD → Docker → AWS (EC2, S3, IAM)**.

![Screenshot of the assistant answering a question with sources](docs/screenshot.png)

## Features

- Upload **PDF, .docx, .txt, .md** files (drag and drop in the browser or via the REST API)
- Answers cite their sources: file name, PDF page and relevance score
- Works with **free** AI models: Google Gemini or Groq, or Ollama on your own computer
- Works with **no AI key at all**: it then returns the most relevant sentences instead
- If the AI model is down or out of quota, it falls back to those sentences instead of failing
- Files stored locally or in **AWS S3**, and reloaded automatically after a restart or redeploy
- 72 automated tests, linting, multi-stage Docker build, health checks, automatic rollback on bad deploys

## How it works

```mermaid
flowchart LR
    U[You in the browser] -->|upload file| API[FastAPI app]
    API --> S[(Storage<br/>local folder or S3)]
    API --> P[Read text<br/>PDF / Word / text]
    P --> C[Split into<br/>overlapping chunks]
    C --> I[TF-IDF index]
    U -->|ask question| API
    API -->|1. retrieve top chunks| I
    API -->|2. question + chunks| L[LLM<br/>Gemini / Groq / Ollama]
    L -->|3. answer with citations| API
    API --> U
```

1. **Ingest**: text is pulled out of each file (one section per PDF page) and split into
   ~200-word chunks that overlap by 40 words, so an answer isn't cut in half at a boundary.
2. **Index**: each chunk becomes a TF-IDF vector (stop words removed, words stemmed so
   "batteries" matches "battery").
3. **Retrieve**: the question is vectorised the same way; cosine similarity picks the top 4 chunks.
4. **Augment**: those chunks are numbered and placed in the prompt with strict instructions to
   answer only from them and cite `[1]`, `[2]`.
5. **Generate**: the LLM writes the answer. With no LLM configured, the best-matching
   sentences are returned instead.

## Tech stack

| Area | Tools |
|---|---|
| App | Python 3.12, FastAPI, Uvicorn, scikit-learn (TF-IDF), pypdf, python-docx |
| AI model | Any OpenAI-compatible API: Gemini, Groq, Ollama, OpenAI |
| Testing | pytest (72 tests), ruff (lint) |
| Containers | Docker (multi-stage build, non-root user, health check), Docker Compose |
| CI/CD | Jenkins declarative pipeline (`Jenkinsfile`), Docker Hub |
| Cloud | AWS EC2 (hosting), S3 (document storage), IAM (role-based access, no stored keys) |
| Version control | Git, GitHub |

## Quick start

### Option A: Python

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                 # Windows: copy .env.example .env  (then add your key)
uvicorn app.main:app --reload --env-file .env
```

Open <http://localhost:8000> and upload the files in `sample_docs/`.

### Option B: Docker

```bash
cp .env.example .env
docker compose up --build
```

### Run the tests

```bash
pytest          # 72 tests
ruff check .    # lint
```

## Configuration

All settings are environment variables (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `none` | `none`, `gemini`, `groq`, `ollama` or `custom` |
| `LLM_API_KEY` | | API key for Gemini or Groq |
| `LLM_MODEL` | preset | Override the model (e.g. `openai/gpt-oss-20b` on Groq) |
| `LLM_BASE_URL` | preset | Any OpenAI-compatible endpoint (with `custom`) |
| `STORAGE_BACKEND` | `local` | `local` or `s3` |
| `S3_BUCKET` / `AWS_REGION` | | Required when `STORAGE_BACKEND=s3` |
| `TOP_K` | `4` | Chunks retrieved per question |
| `CHUNK_SIZE_WORDS` / `CHUNK_OVERLAP_WORDS` | `200` / `40` | Chunking |
| `MAX_UPLOAD_MB` | `10` | Upload size limit |

## API

Interactive docs are at <http://localhost:8000/docs>.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Status, build number, document count |
| `GET` | `/api/documents` | List uploaded documents |
| `POST` | `/api/documents` | Upload a file (multipart field `file`) |
| `DELETE` | `/api/documents/{name}` | Delete a document |
| `POST` | `/api/ask` | `{"question": "...", "top_k": 4}` → answer + sources |

```bash
curl -F "file=@sample_docs/brightpath-warranty-faq.pdf" http://localhost:8000/api/documents
curl -X POST http://localhost:8000/api/ask -H "Content-Type: application/json" \
     -d '{"question": "How long is the e-bike battery warranty?"}'
```

## CI/CD pipeline

```mermaid
flowchart LR
    G[git push to GitHub] --> J[Jenkins polls<br/>every 5 min]
    J --> T[Build test image]
    T --> L[Lint]
    L --> UT[Unit tests<br/>+ JUnit report]
    UT --> B[Build app image<br/>tagged with build no.]
    B --> SM[Smoke test<br/>/health]
    SM --> P[Push to<br/>Docker Hub]
    P --> D[Deploy to EC2<br/>over SSH]
    D --> H{Healthy?}
    H -->|yes| OK[Live]
    H -->|no| RB[Roll back to<br/>previous image]
```

- **CI** runs on every change: a failing test or lint error stops the pipeline before anything ships.
- **CD** pushes the image to Docker Hub and deploys it to EC2. `deploy/remote_deploy.sh` swaps the
  container, waits for `/health`, and **rolls back** to the previous image automatically if the
  new one doesn't come up.
- `/health` reports the Jenkins build number, so you can confirm which build is live.

## AWS architecture

- **EC2** (t3.micro, free-tier eligible) runs the Docker container behind port 80.
- **S3** stores uploaded documents under `documents/`, so they survive redeploys and even
  replacing the server.
- **IAM**: the EC2 instance has an **IAM role** with a least-privilege policy
  (`deploy/s3-access-policy.json`) that allows only list/read/write/delete in that one bucket
  folder. No AWS access keys exist in the code, the image or Git.
- **Security group**: SSH (22) and HTTP (80) are open only to the owner's IP address.

Full step-by-step setup: **[docs/SETUP_GUIDE.md](docs/SETUP_GUIDE.md)**

## Project structure

```
app/
  main.py          FastAPI routes + web page
  assistant.py     The RAG pipeline: store, chunk, index, retrieve, generate
  loaders.py       PDF / Word / text extraction
  chunker.py       Overlapping word chunks
  retriever.py     TF-IDF + cosine similarity, sentence highlighting
  llm.py           OpenAI-compatible chat client + prompt building
  storage.py       Local folder or S3 storage (same interface)
  config.py        Settings from environment variables
  static/index.html  Browser UI
tests/             pytest suite (unit + API tests)
Dockerfile         Multi-stage: base -> test -> runtime
docker-compose.yml Local run
Jenkinsfile        CI/CD pipeline
jenkins/           Jenkins-in-Docker setup (with Docker CLI + SSH)
deploy/            EC2 user data, deploy/rollback script, IAM policy, env template
sample_docs/       Made-up documents to try
```

## Design decisions and trade-offs

| Decision | Why | Trade-off |
|---|---|---|
| TF-IDF retrieval instead of embeddings | Free, no API calls, no GPU, fits in 1 GB RAM on a free-tier EC2 | Matches keywords, not meaning ("car" won't find "vehicle") |
| Any OpenAI-compatible LLM | Swap Gemini / Groq / Ollama by changing one env var | Provider-specific features aren't used |
| Re-index from storage at start-up | Simple; no separate vector database to run | Start-up gets slower with thousands of documents |
| S3 for files + IAM role | Data outlives containers and servers; no secrets to leak | Needs AWS set-up |
| Jenkins on a laptop, polling Git | Free, no public server needed | Up to 5 min delay; a team would use a server + webhooks |
| Multi-stage Dockerfile | Tests run in the same environment as production; runtime image has no test tools | Slightly longer Dockerfile |

## Limitations and ideas for next steps

- Swap TF-IDF for **embeddings** (e.g. `sentence-transformers` or the Gemini embedding API) with a
  vector store like FAISS or Chroma, for meaning-based search
- Add **authentication**: right now anyone who can reach the URL can upload and ask
- Scanned PDFs need **OCR** (e.g. Tesseract); only PDFs with real text work today
- **Streaming** answers word by word; chat history for follow-up questions
- Use **GitHub webhooks** + a hosted Jenkins, or GitHub Actions, instead of polling
- Infrastructure as code with **Terraform** instead of console clicks
- HTTPS with a domain name and a load balancer or Nginx + Let's Encrypt

## Sample questions

Upload both files in `sample_docs/`, then try:

- How many vacation days do new employees get?
- Can store staff work from home?
- How much is mileage reimbursed?
- How long is the e-bike battery warranty?
- Can I return a bike I have ridden?
