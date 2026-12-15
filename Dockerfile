FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.9.21 /uv /usr/local/bin/uv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY manage.py ./
COPY portal ./portal
COPY dashboard ./dashboard
RUN DJANGO_SECRET_KEY="$(python -c 'from secrets import token_urlsafe; print(token_urlsafe(48))')" \
    python manage.py collectstatic --noinput \
    && install -d -m 0700 -o 10001 -g 10001 /data

USER 10001:10001
EXPOSE 8000
CMD ["/bin/sh", "-ec", "python manage.py migrate --noinput; exec gunicorn --bind 0.0.0.0:8000 --workers 1 --access-logfile - portal.wsgi:application"]
