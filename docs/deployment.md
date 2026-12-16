# Deploying to a Hugging Face Space

The app runs as a **Docker Space**: one container with FastAPI + Ollama (CPU) +
ChromaDB. The free "CPU basic" hardware (2 vCPU, 16 GB RAM) is enough for
`qwen2.5:3b` and `nomic-embed-text`, but slow. Read [What to expect](#what-to-expect) first.

> **Note (December 2026):** Hugging Face now requires a paid PRO plan to create
> Docker Spaces; free accounts can only create Static Spaces, which cannot run this app.
> For a free way to share the app, see [sharing_from_laptop.md](sharing_from_laptop.md).

## How it fits together

| File | Purpose |
|---|---|
| `README.md` (YAML block at the top) | Tells Hugging Face this is a Docker Space listening on port 7860 |
| `Dockerfile` | Ubuntu 24.04 + Python + the Ollama binary (CPU libraries only) + both models baked in |
| `deploy/start.sh` | Starts Ollama, pulls models if missing, starts the app, then indexes `data/` |
| `.github/workflows/deploy-hf.yml` | On every push to `main`: run the tests, then push the repo to the Space |

## One-time setup

### 1. Create the Space

1. Sign up / log in at <https://huggingface.co>.
2. Go to <https://huggingface.co/new-space>.
3. **Space name**: `isaii-intelligence`. **SDK**: Docker, template **Blank**. **Hardware**: CPU basic (free). **Visibility**: Public.
4. Click **Create Space**. Leave it empty; the workflow will push the code.

### 2. Create a Hugging Face access token

1. <https://huggingface.co/settings/tokens> → **Create new token**.
2. Type **Write** (or fine-grained with write access to the Space).
3. Copy the token (starts with `hf_`). Treat it like a password.

### 3. Give the token to GitHub

In the GitHub repository → **Settings** → **Secrets and variables** → **Actions**:

* **Secrets** tab → **New repository secret**: name `HF_TOKEN`, value = the token.
* **Variables** tab → **New repository variable**: name `HF_SPACE`, value = `<your-hf-username>/isaii-intelligence`.

### 4. Deploy

GitHub → **Actions** → **Test and deploy to Hugging Face** → **Run workflow**
(or just push to `main`). The workflow:

1. runs the test suite (fake models, ~1 minute);
2. pushes the repository to the Space.

Hugging Face then builds the image. Watch it on the Space page under **Logs → Build**.
The first build takes roughly **10–20 minutes** (it downloads ~2.3 GB of models).

Your app will be at:

* `https://huggingface.co/spaces/<your-hf-username>/isaii-intelligence` (Space page)
* `https://<your-hf-username>-isaii-intelligence.hf.space` (the app directly)

From then on, **every push to `main` redeploys automatically**.

### Without GitHub Actions (manual push)

From your project folder, using the token as the password when git asks:

```bash
git remote add space https://huggingface.co/spaces/<your-hf-username>/isaii-intelligence
```

```bash
git push --force space main
```

## What to expect

| Topic | Reality on free CPU hardware |
|---|---|
| Answer speed | Roughly **30–120 seconds per answer**. Prompt reading (up to 6,000 characters of context) and generation both run on 2 CPU cores. The pipeline view shows "LLM generation: running" during this time |
| First question after a start | Slower still: Ollama loads the model into memory |
| Uploads | Embedding is fast compared to generation. A 20-page PDF takes about a minute |
| Sleeping | Free Spaces sleep after inactivity. The next visitor waits a few minutes while it restarts |
| **Data persistence** | **None on the free tier.** Indexed documents and run history are wiped on every restart or redeploy |
| Access | **Fully open**: anyone with the link can upload, crawl, ask, run evaluations and delete documents |

To make answers faster, lower the context size with Space **Settings → Variables**,
e.g. `ISAII_MAX_CONTEXT_CHARS=3000` and `ISAII_MAX_CONTEXT_CHUNKS=3` (the Space
restarts with the new values).

### Keeping a demo knowledge base across restarts

Because the disk is wiped, put the **public** company documents you want
available in the repository's `data/` folder and commit them. On every start,
`deploy/start.sh` calls `POST /ingest` to index them automatically (watch for
`[start] data/ indexing finished` in **Logs → Container**). Only commit documents
you're allowed to redistribute publicly.

Paid alternative: enable **Persistent storage** in Space settings and set the
variable `ISAII_CHROMA_DIR=/data/chroma_db`.

## Configuration on the Space

Any `ISAII_*` setting from the README can be set under Space **Settings →
Variables and secrets**. Useful ones:

| Variable | Example | Why |
|---|---|---|
| `ISAII_COMPANY_NAME` | `Example Corp` | Used in the system prompt |
| `ISAII_RELEVANCE_THRESHOLD` | `0.55` | After calibrating with the Evaluation section |
| `ISAII_MAX_CONTEXT_CHARS` | `3000` | Faster answers |

Changing the **models** requires a rebuild with build arguments (`LLM_MODEL`,
`EMBEDDING_MODEL` in the Dockerfile) because they are baked into the image.

## Running the same image anywhere else

Any machine with Docker and ~6 GB free RAM:

```bash
docker build -t isaii .
```

```bash
docker run -p 7860:7860 -v isaii-data:/home/ubuntu/data isaii
```

The `-v` volume keeps ChromaDB data between restarts. Open <http://127.0.0.1:7860/>.
To build faster without baking models (they download on first start instead):

```bash
docker build --build-arg PULL_MODELS=0 -t isaii .
```

## Troubleshooting the deployment

| Symptom | Fix |
|---|---|
| Workflow: `HF_TOKEN is not set` | Add the repository secret (step 3) |
| Workflow: deploy job skipped | Add the repository variable `HF_SPACE` |
| Workflow: push rejected / 401 / 403 | Token lacks write access, or `HF_SPACE` has the wrong username/name |
| Space build fails while pulling models | Usually a temporary network problem on the builder: **Settings → Factory rebuild** |
| Space page blank, app URL works | Browser blocked the iframe. Open the `.hf.space` URL directly |
| "Ollama unreachable" in the app | Check **Logs → Container** for `[start] Ollama did not start` |
| Answers time out | Raise `ISAII_LLM_TIMEOUT_SECONDS` (image default 300) or reduce `ISAII_MAX_CONTEXT_CHARS` |

## What was verified before shipping

* The image builds (`PULL_MODELS=0`) and starts as uid 1000, as on Hugging Face.
* Ollama 0.40.22 starts with only the CPU libraries copied in.
* The app serves the dashboard and API on port 7860, with `frame-ancestors https://huggingface.co`.
* Startup indexing of `data/` runs and reports errors without crashing.

**Not verified** in the build environment (its network blocks the Ollama model
registry): the model download during the build, and actual Qwen generation
inside the container. The first real Space build is where that gets confirmed.
Check the build log and ask one question after deploying.
