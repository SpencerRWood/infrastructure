# Environments

Overleaf and CLSI are selected only in dev. They use fresh infrastructure-owned
state, independent MongoDB/Redis, and separately secured UI/compiler routes.
The retired homelab state is discarded during a separately attended cutover;
see [Overleaf deployment](overleaf-deployment.md).

`ansible/playbooks/dev.yml` targets `ansible/inventory/dev` and loads
`environments/dev.yml`. It explicitly enables Postgres and Caddy. Dev Caddy is
bound to Beelink's LAN address `192.168.1.21` on `8080` and `8443`; UFW limits
these ports to `192.168.1.0/24`. Homelab Caddy retains Beelink ports `80` and
`443`. The proxies and their Docker networks are intentionally independent—no
compatibility bridge exists. Its initial Caddyfile is HTTP-only; `8443` is
reserved for later reviewed TLS configuration.
`ansible/playbooks/prod.yml` targets
the separate, currently empty `ansible/inventory/prod` and loads
`environments/prod.yml`, where both components are false. The prod manifest
records future direct `:80/:443` bindings without enabling deployment; TLS
configuration remains an explicit reviewed change.

Adding a component definition does not deploy it to production. A production host,
secret contract, and `services.<name>: true` are all deliberate future work.

Local secrets are names-only examples in `environments/dev.env.example` and
`environments/prod.env.example`. direnv loads one untracked file from
`~/.config/wood/infrastructure/<environment>.env`, then Ansible deploys protected
server-side files. Never commit credentials or print them in logs.

For the always-on dev deployment runner, the Beelink administrator retains the
same untracked `dev.env` at `/home/spencerwood/.config/wood/infrastructure/dev.env`.
The `github_runner` role copies it into the runner account's private `.secrets`
directory; production hosts do not receive this runner role.

The dev Postgres instance is independent from the shared wood-data-platform
cluster. It owns the Dagster, Keycloak, Infisical, and
`synthetic_website_data` workloads; the legacy source remains online for
rollback until its separately approved decommission release.

Open WebUI is retired from the dev service selection, runtime resolver metadata,
proxy routes, application-file backups, and health checks. Its database and
primary application data are retained. Shared PostgreSQL recovery backups may
still contain the retired database. Retain historical recovery sets and
dedicated Open WebUI backup archives under their existing retention rules.

`portfolio_website` also runs on this Postgres instance. The infrastructure-owned
Website Portfolio container uses the private PostgreSQL Docker network; existing
LAN database consumers continue using the restricted LAN endpoint.

Infrastructure Postgres also publishes a LAN-only development endpoint at
`192.168.1.21:25433`. UFW restricts it to `192.168.1.0/24`; `25432` remains
owned by the legacy rollback cluster. This is PostgreSQL TCP, not an HTTP Caddy
route.

Caddy's runtime configuration is written as a protected host file. Website
Portfolio uses a service route on the isolated proxy network and the matching
edge route for `dev-website-portfolio.woodhost.cloud`.
Route fragments under `compose/caddy/routes/` are added only as part of an
individual service migration, together with its Compose definition, database,
secrets, `infrastructure-dev-proxy` membership, validation, legacy shutdown,
and rollback plan. Dev URLs explicitly include alternate ports, for example
`http://dev-<service>.woodhost.cloud:8080`; DNS does not conceal the port.

RAG Service follows the same Caddy route pattern at
`dev-rag-service.woodhost.cloud`. Its pinned image runs both the API and Dagster
code server. Separate Infrastructure Dev Infisical folders hold runtime and
migration credentials; see [RAG deployment](rag-service-deployment.md).

Dagster is selected only in `dev`; production remains disabled. Its protected
runtime environment reads `DAGSTER_POSTGRES_PASSWORD` and
`MACBOOK_DAGSTER_HOST` from the untracked dev environment. The MacBook host is
retained for the independent synthetic website code location on port 4000;
the Codex usage location runs on Beelink. Its route moves only
with the runtime and does not alter homelab Caddy.
