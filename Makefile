.PHONY: test evals lint api ui

test:
	.venv/bin/pytest evals services/api/tests apps/local-daemon/tests -v

evals:
	.venv/bin/pytest evals -v

api:
	.venv/bin/uvicorn app.main:app --app-dir services/api --reload --port 8000

daemon:
	.venv/bin/python -m autocompute_daemon.main

ui:
	npm --prefix apps/desktop-ui run dev
