# Sharing the app from your laptop (free tunnel)

Hugging Face now needs a paid plan for Docker Spaces. The free alternative is to run
the app on your own computer and open a temporary public link to it with
**Cloudflare Tunnel** (`cloudflared`). There is no account to create and no change to the code.

```
Browser (anyone) ──https──▶ trycloudflare.com ──tunnel──▶ cloudflared on your laptop ──▶ http://localhost:8000 (FastAPI + Ollama)
```

## Things to know first

- The link only works **while your laptop is on and both terminals are running**.
  Close either one and the link stops.
- The link is a **new random address every time** you start the tunnel.
- **Anyone with the link can use the app**: they can ask questions, upload documents, and crawl
  websites into your local ChromaDB. Share the link only with the people who need it. Stop the
  tunnel when the demo is over, and keep private documents out of it.
- Answers are as fast as your laptop. The first question after a start is slow while
  Ollama loads the model.

## Steps (Windows, PowerShell)

### 1. Install cloudflared (once)

```powershell
winget install --id Cloudflare.cloudflared
```

Close and reopen PowerShell afterwards so the command is found. To check it installed:

```powershell
cloudflared --version
```

If `winget` is not available, download `cloudflared-windows-amd64.exe` from
<https://github.com/cloudflare/cloudflared/releases/latest>, rename it to
`cloudflared.exe`, and run it from the folder you saved it in (`.\cloudflared.exe ...`).

### 2. Make sure Ollama is running

The Ollama app should be in the system tray. To check that the models are there:

```powershell
ollama list
```

You should see `qwen2.5:3b` and `nomic-embed-text`.

### 3. Start the app (terminal 1)

```powershell
cd isaii-intelligence
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/> and check that the dashboard loads. Leave this terminal open.

### 4. Start the tunnel (terminal 2)

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

After a few seconds it prints a box with an address like:

```
https://some-random-words.trycloudflare.com
```

That is the public link. Open it on your phone (with mobile data, not Wi-Fi) to check
it works from outside. Leave this terminal open too.

### 5. Stop sharing

Press `Ctrl + C` in terminal 2 to stop the tunnel. The app keeps working on localhost.
Press `Ctrl + C` in terminal 1 to stop the app.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `cloudflared` is not recognized | Reopen PowerShell after installing, or use the full path to `cloudflared.exe` |
| Link shows **Error 1033** or **502 Bad Gateway** | The app in terminal 1 is not running, or is on another port. The port in `--url` must match `--port` |
| Dashboard loads, but chat says the model is unavailable | Ollama is not running, or the models are not pulled (`ollama pull qwen2.5:3b`, `ollama pull nomic-embed-text`) |
| Link stopped working later | The laptop slept or a terminal closed. Start both again; you will get a new link |

## Why not Hugging Face?

The repository still contains a working Docker Space setup (`Dockerfile`,
`deploy/start.sh`, `.github/workflows/deploy-hf.yml`, [deployment.md](deployment.md)). It
needs a Hugging Face PRO plan. The GitHub workflow only tries to deploy when
the repository variable `HF_SPACE` is set, so delete that variable while you are not using
Hugging Face. Otherwise every push ends with a failed deploy job.
