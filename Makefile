.PHONY: web db-init db-revision db-upgrade db-downgrade test

web:
	uv run fastapi dev

db-init: db-upgrade

db-revision:
	uv run alembic revision --autogenerate -m "$(MESSAGE)"

db-upgrade:
	uv run alembic upgrade head

db-downgrade:
	uv run alembic downgrade -1

test:
	uv run pytest -v
