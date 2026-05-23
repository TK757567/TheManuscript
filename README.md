# The Manuscript CMS

A small, vulnerable Flask content-management system, themed around the world of *Alan Wake*, built for hands-on **source-code review** practice.

> *"It's not a lake, it's an ocean."* — Cynthia Weaver, Bright Falls

The Manuscript is a runnable single-page app: posts, comments, profiles, admin moderation, a public REST API, and a Swagger doc browser at `/docs`. It's deliberately broken in many small ways and a few big ones. Reading the code carefully and tracing data through it will surface findings ranging from the obvious to the genuinely chainy.

The goal isn't to scan for bugs with a tool. It's to **read the code**.

---

## Quick start

### Docker (recommended)

```bash
docker compose up -d
# → http://localhost:5000
```

The `-d` flag runs the container in the background so your terminal stays free.

To reset the persisted state (uploads, backups, logs):

```bash
docker compose down -v && docker compose up --build
```

### Bare Python

Requires Python ≥ 3.10.

```bash
pip install -r requirements.txt
python3 app.py
# → http://localhost:5000
```

The SQLite database (`manuscript.db`) is created and seeded on first boot.

---

A `BRIGHTFALLS20` coupon is seeded for testing `/api/v1/coupons/apply`.

---

## What's in scope

The application is a regular CMS surface — a SPA front-end and a documented REST API. Source-code review covers the common web-app attack classes:

- **Authentication** — sessions, JWT (`/api/v1/auth/token`), password reset (two flows, both vulnerable)
- **Authorization** — IDOR, mass assignment, missing CSRF protection on sensitive routes
- **Injection** — SQL, OS command, server-side template, XML
- **Deserialization** — pickle, marshal, YAML
- **File handling** — path traversal, archive (zip) extraction, themed file uploads
- **Concurrency** — race conditions in coupons, credit transfer, job claim
- **Network** — SSRF via outbound webhooks, CORS misconfiguration, open redirect
- **Client-side** — DOM XSS in profile rendering, blind XSS in moderation queue
- **Multi-step chains** — several bugs that only matter when two or three are combined

Interactive API documentation is available at `/docs` (Swagger UI) and the raw spec at `/openapi.yaml`.

---

## File map

```
app.py             Flask app, routes, session handling, CORS, password reset endpoints
config.py          Application configuration (secrets, allow-lists)
models.py          SQLite schema + seed data (admin + Bright Falls residents)
auth.py            JWT issuance / verification, auth decorators
utils.py           Preference cookie, email template rendering
api.py             REST API blueprint: users, posts, comments, reports, webhooks, files
admin.py           Admin blueprint: logs, theme upload, backup, diagnostics
jobs.py            Async job queue
reports.py         Analytics, metric formulas, scheduled exports
templates/         Server templates (SPA shell + a small set of legacy templates)
static/            SPA front-end (app.js, styles.css)
exploits/          Pre-existing example exploits (kept as references for reviewers)
```

---

## Reset

The database seeds itself on first run. If you want to start over with a clean slate (admin + 4 residents + their posts):

```bash
rm manuscript.db && python3 app.py
```

---

## License

[MIT](LICENSE) — do whatever you want with this code; just don't deploy it to the public internet without expecting it to be owned.
