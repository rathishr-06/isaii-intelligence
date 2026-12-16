# Deploying on Render (free, permanent link) with the Gemini API

Render's free plan gives a permanent HTTPS address such as
`https://isaii-intelligence.onrender.com`. It cannot run Ollama (512 MB RAM, no GPU),
so this deployment uses the **Google Gemini API** for answers and embeddings:

```
ISAII_LLM_PROVIDER=gemini
  LLM:        gemini-flash-lite-latest   (ISAII_LLM_MODEL to change)
  Embeddings: gemini-embedding-001, 768 dimensions (ISAII_EMBEDDING_MODEL / ISAII_GEMINI_EMBEDDING_DIMENSIONS)
```

Everything else is identical: chunking, ChromaDB, retrieval filters, citations,
evaluation, and the dashboard. Local development keeps using Ollama (the default provider).

The settings live in [`render.yaml`](../render.yaml) (Render Blueprint) and
[`deploy/render-start.sh`](../deploy/render-start.sh).

## Things to know first

- **Privacy:** uploaded documents and questions are sent to Google for embedding and answering.
  Use public company information only. That matches the project rules anyway.
- **Sleep:** free Render services sleep after about 15 minutes without visitors. The next
  visit wakes the service, which takes about a minute.
- **Data is temporary:** the free disk is wiped on every restart and every wake-up, so uploaded
  documents are lost. For documents that should always be there, commit them to
  the `data/` folder. They are indexed automatically on every start.
- **Gemini free-tier limits** are small and vary by model and account. When a limit is hit, the
  app shows "Gemini free-tier quota reached". Wait and retry, or check your limits in
  Google AI Studio.
- **Fully open:** anyone with the link can use the app.

## Step 1: Get a Gemini API key (2 minutes)

1. Open <https://aistudio.google.com/apikey> and sign in with a Google account.
2. Click **Create API key** and copy it.
3. Keep it private: don't paste it in chats, code, or GitHub. It goes only into Render (Step 2).

## Step 2: Create the service on Render (3 minutes)

1. Open <https://dashboard.render.com/register> and choose **GitHub** to sign in. No card is needed.
2. In the dashboard: **New +** → **Blueprint**.
3. Connect the repository `rathishr-06/isaii-intelligence`. If it is not listed, click
   *Configure account* and allow access to it.
4. Render reads `render.yaml` and shows one service, `isaii-intelligence` (Free).
   It asks for **GEMINI_API_KEY**. Paste the key from Step 1.
5. Click **Deploy Blueprint** (or **Apply**).

The first build takes about 5–10 minutes. When the service shows **Live**, the URL is
at the top of the service page (e.g. `https://isaii-intelligence.onrender.com`).
If that name is taken, Render adds a short suffix.

Each push to `main` redeploys automatically.

## Checking it works

- Open the URL. The top bar should say **Gemini API connected**.
- **System** section: the *LLM model* and *Embedding model* tiles say whether the API lists them.
- Upload a small company document, then ask a question about it.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Top bar: "Gemini API unreachable", "Gemini rejected the API key" | Wrong or missing key: Render → service → **Environment** → edit `GEMINI_API_KEY` → Save (it redeploys) |
| "The Gemini LLM generation model was not found" | Google renamed or retired the model. Set `ISAII_LLM_MODEL` in Render → Environment to a model listed under **System → Gemini API** |
| "Gemini free-tier quota reached" | Free daily/minute limit used up. Wait, or set `ISAII_LLM_MODEL` to a model with a higher free limit |
| Page takes a minute to load | The service was asleep (normal on the free plan) |
| Uploaded documents disappeared | The free disk resets on restart/sleep. Commit permanent documents to `data/` |
| Build failed | Render → service → **Events / Logs**. Send the error lines (never the key) |

## Switching back to Ollama

Local runs are unaffected. Without `ISAII_LLM_PROVIDER`, the app uses Ollama with
`qwen2.5:3b` and `nomic-embed-text` as before. Vectors from the two providers are stored in
separate collections (`company_knowledge` vs `company_knowledge_gemini`) because they are not comparable.
