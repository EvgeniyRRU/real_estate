.PHONY: web db-init test

web:
	uv run fastapi dev

db-init:
	uv run python -m app.db.init_db

test:
	uv run pytest -v
