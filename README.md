# Draconian CMS — Source Code Review Challenge

A deliberately vulnerable Flask content management system built for **static source code analysis training**.  
The application is runnable, but the goal is to find vulnerabilities by reading the code — not by running it.

## Setup (optional, for dynamic validation)

```bash
pip install -r requirements.txt
python app.py
# Runs on http://localhost:5000
```

## Vulnerability Categories Present

The codebase contains **21 vulnerabilities** spanning:

| Category | Count | Difficulty |
|---|---|---|
| Hardcoded Secrets | 4 | Easy |
| Injection (SQL, Command, Template) | 5 | Medium–Expert |
| Insecure Deserialization | 1 | Hard |
| Broken Authentication (JWT, Session) | 2 | Medium–Hard |
| Broken Access Control (IDOR, Mass Assignment) | 2 | Medium–Hard |
| XML External Entities (XXE) | 1 | Medium |
| Server-Side Request Forgery (SSRF) | 1 | Medium-Hard |
| Cross-Site Scripting (Stored + Reflected) | 2 | Easy–Medium |
| Path / Archive Traversal | 2 | Medium–Hard |
| Race Condition | 1 | Hard |
| CORS Misconfiguration | 1 | Medium |
| Open Redirect | 1 | Medium |
| Sensitive Data Exposure (weak crypto) | 1 | Medium |
| Timing Attack | 1 | Hard |

## Challenge Rules

1. **Static analysis only** — find vulnerabilities by reading source files.
2. For each finding document: file, line/function, vulnerability class, a one-sentence proof-of-concept.
3. Some vulnerabilities **span multiple files** — trace the data flow.
4. Several code paths contain **red herrings** — code that looks suspicious but is actually mitigated.

## Hints (read only if stuck)

- Pay close attention to which inputs are parameterized vs. interpolated.
- Pickled data does not have to arrive via a form field.
- An allowlist that checks one parameter does not protect all parameters.
- Jinja2's `| safe` filter opts out of autoescaping.
- `requests` follows redirects by default.
- A value read from a database is not necessarily "trusted".
- Algorithm names in JWT headers are advisory by default in naïve implementations.
- `//evil.com` is a valid protocol-relative URL in browsers.
- ZIP member names can contain `../` even when they do not start with `/`.

## File Map

```
app.py      — Flask app, routes, session handling, CORS
config.py   — Application configuration and secrets
models.py   — Database layer, password hashing, search queries
auth.py     — JWT issuance and verification, auth decorators
utils.py    — Preference serialisation, email template rendering
api.py      — REST API: users, posts, XML import, webhooks, coupons
admin.py    — Admin panel: logs, theme upload, backup, diagnostics
templates/  — Jinja2 HTML templates
```
