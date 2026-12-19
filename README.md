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

Each optional `service_inventory` entry can include a `group` label. The
notification filter keeps only groups with matching services. A local
`admin_tunnel` contains a loopback HTTP URL and a relative PowerShell
command. Only administrators see tunnel cards in Apps. The browser does
not run the command. It opens the local address after the administrator
starts the tunnel. The automation cards show service state and configured
backup or emergency actions. They cannot confirm peer sync or relay state.
Keep actual device snapshots in the ignored `runtime/` directory.

A snapshot uses `schema_version: 1`, a timezone-aware ISO 8601 `collected_at`
timestamp, a `metrics` object, and a `services` object. Metrics are numeric
(with temperatures in Celsius and memory and disk sizes in bytes). Service
keys are `lan_ssh`, `tailscale_ssh`, `docker`, and `heartbeat`. Use systemd
states such as `active`, `inactive`, and `failed`. Missing readings are shown
as unavailable. Snapshots can include an optional `containers` list with each
running container's `name`, `cpu`, `memory_used`, and `memory_limit`.
Container readings share the snapshot timestamp.

## Operator documentation

The host may provide a read-only `project/report.json` beside the status
snapshot. Version 1 contains a Git revision, UTC check time, a dictionary of
approved Markdown documents, and metadata-only configuration results. Only
administrators can open these pages. The portal never reads a checkout,
follows a filesystem path from a URL, or applies configuration changes.

## Run tests

```powershell
uv run --env-file .env --locked python manage.py test
```

## Container releases

A push to `main` builds an ARM64 image and runs the Django tests inside that image.
Successful runs publish a commit tag to the public GitHub Container Registry package
and advance its `main` tag for the current branch head. Deployments can pull without a
registry credential and pin the resulting image digest.
