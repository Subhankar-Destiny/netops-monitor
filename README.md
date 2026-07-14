# NetOps Monitor

A deployable infrastructure monitoring dashboard built with Python, Flask and SQLite. It is designed for public portfolio testing and uses cloud-friendly HTTP, TCP and DNS checks instead of depending on ICMP ping.

## Features

- HTTP/HTTPS availability checks with response codes and latency
- TCP port connectivity checks
- DNS resolution checks
- On-demand checks for one monitor or all monitors
- SQLite persistence and recent check history
- Responsive operations dashboard
- JSON API at `/api/monitors`
- Health endpoint at `/health`
- Render deployment blueprint included

## Quick test examples

- HTTP: `https://example.com`
- TCP: `github.com`, port `443`
- DNS: `openai.com`

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5001`.

## Deploy on Render

1. Push this repository to GitHub.
2. Sign in to Render using GitHub.
3. Create a new **Blueprint** and select this repository, or create a Web Service manually.
4. Build command: `pip install -r requirements.txt`
5. Start command: `gunicorn app:app`

Render will provide a public URL anyone can open.

## Portfolio note

This project demonstrates backend development, database design, network-service testing, REST endpoints, error handling, deployment configuration and responsive UI design.
