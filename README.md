# Homelab Portal

A local Django dashboard pilot with sign-in and a read-only overview. The default view uses sample data. The portal can also read a local device snapshot.

## Start locally

Install Python 3.12 and [uv](https://docs.astral.sh/uv/). In the repository root, run these PowerShell commands:

```powershell
uv sync --locked

if (-not (Test-Path .env)) {
    uv run --locked python -c "import secrets; print('DJANGO_SECRET_KEY=' + secrets.token_urlsafe(48)); print('DJANGO_DEBUG=1')" |
        Set-Content -Encoding ascii .env
}

uv run --env-file .env --locked python manage.py migrate
uv run --env-file .env --locked python manage.py createsuperuser
uv run --env-file .env --locked python manage.py runserver
```

Open [the local portal](http://127.0.0.1:8000/) and sign in with the username and password you chose in the terminal. Leave the email prompt blank if you do not need an email address. Choose the password in the terminal.

The development server binds to loopback by default. Keep the environment file, SQLite database, real device inventory, and logs local. Use the sample dataset for public examples or screenshots.

## Read a local device snapshot

Place a compatible version 1 JSON snapshot in `runtime/status.json` and add
`HOMELAB_STATUS_FILE=runtime/status.json` to your local `.env`. Restart the
development server after changing `.env`. The dashboard shows the recorded UTC
timestamp for that file. Snapshots older than three minutes are marked stale.
Missing or invalid snapshots are shown as unavailable. Snapshots can include an optional `containers` list with each
running container's `name`, `cpu`, `memory_used`, and `memory_limit`.
Container readings share the snapshot timestamp.
Keep actual device snapshots in the ignored `runtime/` directory.

A snapshot uses `schema_version: 1`, a timezone-aware ISO 8601 `collected_at`
timestamp, a `metrics` object, and a `services` object. Metrics are numeric
(with temperatures in Celsius and memory and disk sizes in bytes). Service
keys are `lan_ssh`, `tailscale_ssh`, `docker`, and `heartbeat`. Use systemd
states such as `active`, `inactive`, and `failed`. Missing readings are shown
as unavailable. Snapshots can include an optional `containers` list with each
running container's `name`, `cpu`, `memory_used`, and `memory_limit`.
Container readings share the snapshot timestamp.

## Run tests

```powershell
uv run --env-file .env --locked python manage.py test
```

## Container releases

When release publishing is enabled, a push to `main` builds an ARM64 image and runs the Django
tests inside that image. Successful runs publish a commit tag and advance
the `main` tag for the current branch head. The workflow requires an existing private package and `PORTAL_RELEASE_ENABLED=true` before publishing.
Deployments can resolve the moving tag and pin the resulting image digest.
