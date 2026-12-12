# LeetSync

A sleek web app & auto-sync tracker for LeetCode. It checks your solved questions, analyzes weak topics, suggests your next challenge in **3 modes** (**Weak Focus**, **Topic I Pick**, or **Random**), and auto-syncs whenever you submit an **Accepted** solution on LeetCode.

## Deploy to Vercel

1. Push/import this repository into [Vercel](https://vercel.com/new).
2. Leave the build settings at defaults (Vercel automatically serves `public/` and routes `/api/*` to the Python serverless function `api/index.py` via `vercel.json`).
3. No environment variables or database setup required — client state & auto-sync continuity persist in browser `localStorage`, while `/api/*` fetches live from LeetCode GraphQL.

## Run Locally (with SQLite + Background Sync)

```bash
python3 server.py
```

Open `http://127.0.0.1:8765` in your browser and enter your LeetCode username.

### Standalone CLI (`sync.py`)

```bash
python3 sync.py --username <your-handle> --once
python3 sync.py --watch 30
python3 sync.py --suggest weak
python3 sync.py --suggest topic --topic dynamic-programming --difficulty MEDIUM
python3 sync.py --suggest random --difficulty EASY
```
