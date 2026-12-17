![timetabler](docs/assets/timetabler-banner.png)

**Timetabler** is a self-hosted Telegram bot that turns Google Sheets timetables into live schedule subscriptions. It watches the spreadsheet, understands real timetable structure, detects every revision, and delivers precise updates to students, teachers, group chats, and channels.

![Python](https://img.shields.io/badge/python-3.13-blue)
![aiogram](https://img.shields.io/badge/aiogram-3.x-2aabee)
![PostgreSQL](https://img.shields.io/badge/postgresql-asyncpg-336791)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

🌍 **Other languages:** [RU](README.ru.md)

---

## ✨ Features

- **Revision-aware publishing** — spreadsheet changes do not go straight to subscribers. A revision first settles while the sheet is being edited, then becomes a publication. Large or suspicious changes can require manual approval with a structural diff.
- **Schedule quality guard** — overlapping group lessons, double-booked teachers or rooms, missing slots, duplicate rows, and curator-hour-only snapshots are detected before publication. Responsible schedule admins receive a rich anomaly report and get a configurable correction window.
- **A parser for real timetables** — subgroups, half-lessons, chained lessons, curator hours, explicit times, shared audiences, trailing notes, and malformed sheet artifacts are handled as domain concepts, not regex accidents.
- **Personal delivery** — students subscribe to their main group and any observed groups; teachers can bind themselves by surname and receive their own teaching schedule.
- **Groups, chats, and channels** — the same revision pipeline feeds private messages, configured group chats, and moderated channels without duplicating business logic.
- **No duplicate messages** — old schedule messages are replaced after delivery, so the visible schedule is always the latest one and re-sending a day is safe.
- **Human-readable diffs** — users see what changed in their group: moved, removed, and added lessons, rather than receiving an unexplained new table.
- **Search inside the day** — one-off lookup by group, teacher, or room with fuzzy matching for teacher names.
- **Telegram-native administration** — users, bans, sheet bindings, group aliases, calendar previews, XLSX export, re-parsing, re-sending, delivery errors, and mass broadcasts are managed inside the bot itself.

## 🧠 How it works

```text
Google Sheets → snapshot → timetable parser → revision pipeline → audience planner → Telegram delivery
```

Timetabler polls the bound spreadsheet for the relevant study day. The raw grid is normalized, hashed, parsed, and resolved into lessons with concrete timing. If the content changed, the bot creates or refreshes a revision.

A revision is not just a database row: it has an explicit lifecycle. New schedules can settle quickly, while edits wait for stable polls or a settling timeout. If a stable revision contains blocking anomalies, it enters an anomaly review state: admins are notified and the publication pipeline pauses long enough for the sheet to be corrected. Rollbacks to the already published content are discarded. Structural diffs are computed against the parent revision and stored in a machine-readable form; presentation formatting happens only at the Telegram boundary.

After approval, the publication pipeline plans the audience, creates delivery rows, sends messages through channel/chat/direct delivery services, finalizes the revision, reports operational statistics to the creator, and distributes the XLSX copy to schedule admins.

## 📱 Inside the bot

The first launch asks whether the user is a student or a teacher. Students choose their main group and can observe additional groups. Teachers find themselves by surname, after which the bot builds their personal schedule view and can also follow a group they supervise.

The main menu is intentionally compact:

- **Today / next study day** — personal schedule messages;
- **Search** — one-off lookup by group, teacher, or room;
- **Subscriptions** — main group, observed groups, teacher subscriptions, and teacher identity;
- **Chats** — schedule setup for group chats where the user is an administrator;
- **Feedback** — direct contact with the bot author.

Teacher search is deliberately separate from teacher subscription. Looking up a teacher once happens in search; subscribing to future updates happens either in the subscriptions hub or through a contextual button attached to the teacher search result.

## 🛠 Administration

The creator gets a control panel inside Telegram rather than a separate web interface:

- user list, activity, roles, schedule admins, bans, and delivery state;
- spreadsheet bindings by weekday;
- study group numbers and aliases;
- schedule calendar with previews and XLSX export;
- manual approval or rejection of large revisions, plus a configurable anomaly correction window;
- re-parse and re-send operations for any date;
- connected chats, channels, and delivery errors;
- immediate or scheduled mass broadcasts filtered by courses, specialties, groups, or subscription count.

## 🚀 Quickstart

Requirements:

- Python 3.13+
- PostgreSQL
- a Telegram bot token
- a Google service-account JSON key with access to the timetable spreadsheets
- [`uv`](https://docs.astral.sh/uv/)

Install and configure:

```console
uv sync
cp secret_data/config.example.toml secret_data/config.toml
```

Fill in `secret_data/config.toml`:

```toml
[bot]
token = "..."
creator_id = 123456789

[postgres]
host = "localhost"
port = 5432
user = "postgres"
password = "postgres"
name = "timetabler"

[google]
credentials_path = "secret_data/credentials.json"
```

Share the timetable spreadsheets with the service-account email, then run migrations and start the bot:

```console
uv run alembic upgrade head
uv run python -m timetabler
```

For development:

```console
just verify                 # ruff + strict mypy
.venv/bin/python -m pytest tests/ -q
just watch                  # restart the bot on Python changes
```

## 🏗 Architecture

The codebase follows a strict layered direction:

```text
domain → application → infrastructure → presentation
```

- `domain` contains timetable, revision, timing, user, group, and recipient concepts.
- `application` contains use cases, operational models, ports, scheduling workflows, delivery planning, and administration logic.
- `infrastructure` contains Google Sheets, parsing, configuration, and PostgreSQL adapters.
- `presentation` contains Telegram handlers, aiogram-dialog windows, rich message rendering, and Telegram adapters.
- `bootstrap` is the only composition root.

Repositories are exposed as narrow use-case-oriented ports. Revision state transitions, publication preparation, delivery execution, and finalization are explicit application services rather than hidden DAO side effects.

Operational invariants, deployment notes, parser rules, database transaction boundaries, and architectural constraints are documented in [AGENTS.md](AGENTS.md).

## Stack

aiogram 3 · aiogram-dialog · dishka · SQLAlchemy async · asyncpg · Alembic · Google Sheets API · uv · just

---

MIT 2025-2026 | made by [kolo](https://t.me/kolo_id) 🦀
