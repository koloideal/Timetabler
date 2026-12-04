install:
    uv sync

run:
    uv run python -m timetabler

watch:
    uv run watchfiles --filter python 'python -m timetabler' src

lint:
    .venv/bin/ruff check src --select F,E9,PLE

typecheck:
    .venv/bin/mypy src/timetabler --strict --ignore-missing-imports

verify: lint typecheck

migrate:
    .venv/bin/alembic upgrade head

migrate-diffs:
    .venv/bin/python scripts/migrate_revision_diffs.py

migrate-diffs-dry-run:
    .venv/bin/python scripts/migrate_revision_diffs.py --dry-run
