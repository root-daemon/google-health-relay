# Contributing

Thanks for helping. Short version:

1. Fork, then `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest`.
2. Make the change. Add fields; never rename or remove existing ones (readers depend on them).
3. Run `pytest -q`, and dry-run what you touched: `.venv/bin/python health_relay.py once | heart | type <type>`.
4. Open a PR using the template.

Never commit `token.json`, client secrets or real health data. Use small, made-up records in tests.
Coding agents: follow [AGENTS.md](AGENTS.md).
