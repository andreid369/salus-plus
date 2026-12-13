# Contributing

Thanks for your interest! Bug reports, hardware reports (which thermostat models work), translations and pull requests are welcome.

## Try it without a thermostat

```bash
pip install -r requirements.txt
bash demo/run_demo.sh        # http://127.0.0.1:9101, login: demo@example.com / demo-password-123
```

This starts a simulated Salus cloud (`tests/mock_salus.py`), a fake Open-Meteo (`demo/demo_meteo.py`) and fills the database with random demo data.
Stop it with `pkill -f 'uvicorn (tests.mock_salus|demo.demo_meteo|tests.mock_telegram|app.main)'`.

## Guidelines

- **Never include real credentials, device IDs, tokens or personal data** in code, tests, screenshots, issues or logs.
- Keep it simple: standard library + the few dependencies in `requirements.txt`; the frontend is a single vanilla-JS page (no build step).
- Every user-visible string goes through `T('…')` in the frontend and, if it comes from the server, through `app/i18n.py`. The English text is the translation; the keys are the original Romanian strings (this project started in Romanian). New languages: add a dictionary next to `EN` in `static/i18n.js`.
- Update the README when behaviour changes.
- Before a PR: `python -m compileall app tests demo` and `node --check static/app.js static/i18n.js`.
- Source comments are still mostly in Romanian; English comments in new code are preferred.
