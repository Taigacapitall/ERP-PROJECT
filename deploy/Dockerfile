# Versions épinglées, publiées depuis plus de 14 jours au 2026-12-25 (D-9, ADR-042).

# -- front construit avant la mise en production (D-3) --------------------------------------------
FROM node:22.22.0-bookworm-slim AS front
WORKDIR /web
COPY web/package.json web/package-lock.json web/.npmrc ./
RUN npm ci --no-audit
COPY web/ ./
RUN npm run build

# -- proxy HTTPS et fichiers statiques ------------------------------------------------------------
FROM caddy:2.11.4-alpine AS proxy
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=front /web/dist /srv/web

# -- API et worker : partent de l'image du serveur, donc pg_dump et pg_restore sont en 16 ---------
FROM postgres:16.16-bookworm AS app
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv \
 && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin vorpal \
 && install -d -o vorpal -g vorpal -m 700 /var/lib/vorpal/sauvegardes
COPY deploy/requirements.lock /tmp/requirements.lock
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock
COPY vorpal /app/vorpal
COPY scripts /app/scripts
# Lisible par le compte « vorpal », quels que soient les droits (umask) du poste qui construit.
RUN chmod -R a+rX /app
ENV PATH=/opt/venv/bin:$PATH PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=UTC
WORKDIR /app
USER vorpal
ENTRYPOINT []
CMD ["uvicorn", "--factory", "vorpal.plateforme.api.bootstrap:create_app_from_environ", \
     "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
