.PHONY: test evals lint api ui controller gui-demo helper controller-bundle

test:
	.venv/bin/pytest evals services/api/tests apps/local-controller/python/tests -v

evals:
	.venv/bin/pytest evals -v

api:
	.venv/bin/uvicorn app.main:app --app-dir services/api --reload --port 8000

controller:
	.venv/bin/python -m autocompute_controller.main ping

ui:
	npm --prefix apps/desktop-ui run dev

gui-demo:
	.venv/bin/python -m autocompute_controller.main run --goal "open Notes and type: hello from AutoCompute" --decider heuristic

helper:
	swift build --package-path apps/local-controller/swift

controller-bundle:
	.venv/bin/pyinstaller apps/local-controller/python/autocompute_controller.spec --noconfirm --distpath apps/local-controller/python/dist --workpath /tmp/autocompute-pyinstaller
