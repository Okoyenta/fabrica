# fabrica: Apps Repository Build Guide

Dec 12, 2026 · @Evaristus Okoyenta · Draft: nothing in fabrica is built yet

## Summary

fabrica is the apps monorepo. It holds the products Peel, Relay, Errand and Trim, the company website and blogs, and the shared packages they are built from (design tokens, UI, patterns, platform adapters, analytics, the AI layer, the engine core). It uses pnpm workspaces and Turborepo.

**Each product has three parts:**

| Part | Built with | Runs on | Deployed by |
| --- | --- | --- | --- |
| **Web app**: the screens people use in a browser | Vite, React, TanStack Router and TanStack Query; static files | Cloudflare Pages | fabrica (upload to Pages) |
| **API**: the server the web and mobile apps call; holds the logic and the data access | Express on Node.js, packaged as a Docker image | The prod `app` server, behind Cloudflare Tunnel | pons (from the image fabrica builds) |
| **Mobile apps**: iOS and Android | Capacitor, wrapping the same web app | People's phones, via the App Store and Google Play | fabrica (store uploads) |

Some products also have a **worker** (background jobs, agents) that runs on the `workers` server, deployed by pons like an API. The company **site and blogs** are static sites on Pages, built with Vite and TanStack Start.

**TypeScript is the main language.** Python and Rust are used where they do a job TypeScript does badly: Python for AI and data work, Rust for CPU-heavy hot paths. One Turborepo graph drives all three.

**A container registry** is a private store for Docker images. fabrica's CI builds each API, worker or service into an image and pushes it there. The servers pull the image from the registry and run it. We use the OCI Container Registry (500 GB free, and reached from inside OCI). Web apps and sites need no registry: they are plain files uploaded to Pages.

fabrica never logs in to a server, never holds server or database admin credentials, and never changes cloud resources.

| fabrica owns | Others own |
| --- | --- |
| Web apps, APIs, workers, mobile apps, sites; tests; Dockerfiles; migrations | Where and when an API or worker image runs (pons) |
| Shared packages and crates, in TypeScript, Python and Rust | Servers, databases, registry, DNS, Pages projects (terra) |
| Image builds; version PRs into pons | API secrets and config values (pons) |
| Web app and site uploads to Pages; mobile builds and store uploads | Pages projects, domains, deploy and registry tokens (terra); store accounts (owner) |
| Event tracking (PostHog) and the Google Analytics tag on the sites | Analytics keys for the APIs (pons); the GA4 and PostHog accounts (owner) |
| Each API's `/healthz`, `/readyz`, `/metrics` and structured logs | Prometheus, Grafana, alert routing, business dashboards (pons) |
| The Keycloak login theme, once wanted | Running Keycloak (pons) |

The Python CLI media editor (`maximus`) is a separate repository and shares no code with fabrica.

## Decisions (12 Dec 2026)

| Question | Decision |
| --- | --- |
| Languages | TypeScript by default. Python for AI, ML and data pipelines. Rust for CPU-heavy code. A new use of Python or Rust records why in a short ADR (`docs/adr/`) |
| Web apps | Vite, React, TanStack Router (file-based routes, type-safe) and TanStack Query, built as a static single-page app and uploaded to Cloudflare Pages |
| Site and blogs | Vite with TanStack Start, prerendered to static HTML at build time (so search engines see real pages), uploaded to Pages |
| APIs | Express on Node.js LTS, TypeScript, one per product, in a Docker image run by pons on `app` |
| Mobile | Capacitor, wrapping each product's web app build into iOS and Android apps |
| Python services | FastAPI on Uvicorn; uv workspace; Ruff, Pyright, pytest |
| Rust | Cargo workspace; Axum for services; napi-rs for native add-ons in the Express APIs; wasm-bindgen for the web and mobile apps |
| Container registry | OCI Container Registry, `fra.ocir.io/<namespace>/fabrica/<name>`. A linked terra change creates the repositories and the push and pull tokens |
| CI runners | GitHub's native arm64 runners (`ubuntu-24.04-arm`, available to private repositories, counted against the plan's free minutes) for images; no QEMU emulation |
| URLs | Web app `<app>.appliedintelligent.com`, staging `<app>-staging.appliedintelligent.com` (Pages). API `<app>-api.appliedintelligent.com`, staging `<app>-api-staging.appliedintelligent.com` (on `app`). Login `auth.appliedintelligent.com` (shared Keycloak, realms `prod` and `staging`) |
| Shared services | One Keycloak and one Kill Bill for both environments, kept apart by realm and tenant |
| Analytics | Google Analytics 4 for the site and blogs; PostHog Cloud EU for product analytics in the web apps, mobile apps and APIs; business dashboards in pons's Grafana |
| Keycloak theme | Upstream Keycloak's theme to start. When a branded login is wanted, `packages/keycloak-theme` (Keycloakify, built from `tokens` and `ui`), shipped as fabrica's own `keycloak` image |
| Still open | The site and blog domains; what each product needs; how iOS builds run (see "Mobile apps"); the analytics consent policy |

## How fabrica fits in

| Step | Repo | What happens |
| --- | --- | --- |
| 1 | fabrica | A PR merges to `main` |
| 2 | fabrica | CI builds an arm64 image for each changed API, worker or service, pushes it with a version tag and records the digest |
| 3 | fabrica → pons | The release bot opens a PR in pons bumping `environments/staging/versions.yml`; pons merges it by itself and deploys staging |
| 4 | fabrica | CI builds each changed web app once and uploads it to its `<app>-staging` Pages project with the staging config |
| 5 | fabrica → pons | `promote` opens a pons PR copying the API's digest to prod; the owner merges it and starts pons's prod deploy |
| 6 | fabrica | `promote` uploads the **same** web app build to the `<app>` Pages project with the prod config, once the API it needs is live in prod |
| 7 | fabrica | Mobile releases are cut from a tested commit: Android to Google Play, iOS to the App Store, through each store's testing track first |
| Sites | fabrica | A merge uploads a preview build; the owner starts the production upload |

**The API is always released before the clients that need it**, and an API never breaks the clients already out there. See "API compatibility".

## Accounts and prerequisites

- **GitHub:** repository `fabrica` in the same organisation. On the free plan, private repositories have no branch protection and no required reviewers. Change `main` by PR only, and treat starting a production workflow by hand as the approval, as terra and pons do. Actions minutes are limited per month; arm64 and especially macOS runners use them up fastest.
- **A GitHub App, `fabrica-release`**, installed on `pons` only, with `contents: write` and `pull-requests: write`. fabrica's CI uses it to open version PRs. The default `GITHUB_TOKEN` cannot write to another repository, and PRs it opens do not start workflows.
- **Registry push token:** issued by terra's bootstrap (user `registry-push`). The owner copies it into fabrica's `release` environment at creation and at every rotation.
- **Cloudflare Pages deploy token:** issued by terra's bootstrap (`pages_deploy_token`). The owner copies it into the `web-staging`, `web-prod` and `sites-*` environments. It can write to any Pages project in the account (Cloudflare cannot scope it further; accepted in terra spec 008).
- **Apple Developer Program** (99 USD a year) and **Google Play Console** (25 USD once). These are the first costs in the stack outside the free tiers; they are needed only when the first mobile app ships.
- **Google Analytics 4:** one property per site (or one property with a data stream per site), set up by the owner.
- **PostHog Cloud EU:** projects `prod` and `staging`, set up by the owner.
- **Local tools:** Node.js LTS (pinned in `.nvmrc` and `engines`), pnpm through Corepack (pinned in `packageManager`), uv (`.python-version`), rustup (`rust-toolchain.toml`), Docker with buildx, `wrangler`; for mobile, Android Studio, and Xcode on a Mac.

## Repository layout

```
fabrica/
├── apps/
│   ├── peel/
│   │   ├── web/             # Vite + React + TanStack Router → Pages projects peel, peel-staging
│   │   ├── api/             # Express → image peel-api; migrations/; Dockerfile
│   │   ├── worker/          # optional → image peel-worker (TypeScript, Python or Rust)
│   │   └── mobile/          # Capacitor: capacitor.config.ts (webDir: ../web/dist), ios/, android/
│   ├── relay/   (same)
│   ├── errand/  (same)
│   └── trim/    (same)
├── services/                # stand-alone Python or Rust deployables shared by products
│   ├── <name>-py/           # FastAPI: pyproject.toml, Dockerfile, thin package.json
│   └── <name>-rs/           # Axum: Cargo.toml, Dockerfile, thin package.json
├── sites/                   # Vite + TanStack Start, prerendered
│   ├── site/                # → Pages project "site"
│   ├── blog-1/              # → Pages project "blog-1"
│   └── blog-2/              # → Pages project "blog-2"
├── packages/                # TypeScript libraries
│   ├── tokens/              # design tokens: the source for ui, sites and the Keycloak theme
│   ├── ui/                  # React components (web apps, mobile apps, sites)
│   ├── patterns/            # composed screens and flows
│   ├── client/              # browser and mobile side: auth (OIDC + PKCE), API client, runtime config
│   ├── server/              # Express side: auth middleware, errors, CORS, health, metrics, logging
│   ├── platform/            # server adapters: storage (S3), billing (Kill Bill), mail, queue
│   ├── analytics/           # tracking plan; PostHog (apps, APIs) and GA4 (sites) wrappers
│   ├── ai/                  # the AI layer: model calls, prompts, tools, evaluation helpers
│   ├── engine/              # engine core shared by the products
│   ├── contracts/           # OpenAPI and JSON Schema: the source of cross-language types
│   ├── config/              # shared eslint, tsconfig, vitest config
│   └── keycloak-theme/      # later: Keycloakify theme
├── python/                  # Python libraries (uv workspace members)
├── crates/                  # Rust libraries (Cargo workspace members), with napi-rs / wasm bindings
├── tooling/
│   ├── docker/              # Dockerfile templates per language, base image digests
│   └── dev/compose.yml      # local MySQL, PostgreSQL+pgvector, MinIO, Keycloak
├── docs/adr/
├── .github/workflows/
├── turbo.json  pnpm-workspace.yaml  package.json  .nvmrc  .npmrc
├── pyproject.toml  uv.lock  .python-version
├── Cargo.toml  Cargo.lock  rust-toolchain.toml
└── README.md
```

**Dependency rules** (enforced by lint and CI):

- Deployables (`apps/*/*`, `services/*`, `sites/*`) may depend on libraries; libraries never depend on deployables.
- Browser and mobile code (`web`, `mobile`, `client`, `ui`) never imports server packages (`server`, `platform`), so no server secret or SDK can end up in a bundle.
- `platform` is the only package that imports vendor SDKs (S3, Kill Bill); `analytics` is the only one that imports PostHog or the GA tag.
- Languages meet only at defined boundaries (below), never by importing each other's source.

## Web apps

- **Stack:** Vite, React, TanStack Router (file-based, type-safe routes and search params) and TanStack Query (server state, caching, retries). Output is static files: no server runs for the web app.
- **Hosting:** two Pages projects per product, `<app>-staging` and `<app>`, each with its custom domain. Two projects, not one with preview branches, so each environment has a real domain of its own.
- **Build once, configure per environment.** Vite bakes `import.meta.env` values in at build time, which would force a separate build per environment. Instead the bundle reads `/config.json` at start-up (API URL, OIDC issuer and client id, PostHog key, environment name). CI builds once, then uploads the same bundle twice: with the staging `config.json` to `<app>-staging`, and later with the prod one to `<app>`. What was tested is exactly what ships.
- **Sign-in:** OpenID Connect authorization code flow with PKCE against `auth.appliedintelligent.com` (realm from `config.json`), as a public client. Access tokens are kept in memory and refreshed silently; they go to the API as `Authorization: Bearer`. No cookies cross between Pages and the API, so the same flow works on mobile.
- **Pages settings:** a `_headers` file sets a strict Content Security Policy (connect only to the product's API, `auth`, and PostHog's EU host), `X-Frame-Options: DENY` and long caching for hashed assets; a `_redirects` file sends every route to `index.html`.

## APIs

- **Stack:** Express on Node.js LTS, TypeScript, one per product, in `apps/<app>/api`.
- **Shared middleware** from `packages/server`: JWT validation against Keycloak's keys (issuer and audience from the environment), request ids, JSON error format, CORS, `/healthz`, `/readyz`, `/metrics`, structured logging, graceful shutdown.
- **CORS:** allow only the product's own web origin (`https://<app>.appliedintelligent.com`, or the staging one) and the Capacitor origins (`capacitor://localhost` on iOS, `https://localhost` on Android). Nothing else.
- **Routes are versioned:** `/v1/…`. See "API compatibility".
- **The OpenAPI description** of each API lives in `packages/contracts`. The typed API client in `packages/client` and any Python or Rust callers are generated from it.
- Data access through `platform` and the app's own MySQL database. Files go to the media bucket with signed URLs; Kill Bill is called on the internal network with the environment's tenant.

## Mobile apps (Capacitor)

- **One code base:** each product's `mobile/` folder holds the Capacitor config and the native `ios/` and `android/` projects. They load the web app's build (`webDir: ../web/dist`). Native features (camera, files, push notifications, secure storage) come from Capacitor plugins, wrapped in `packages/client` so the web build degrades gracefully.
- **Two flavours per app:** `staging` and `prod`, with different bundle ids (`…peel.staging` and `…peel`), app names and `config.json`. Testers install staging builds through TestFlight and Google Play internal testing; the public only gets prod.
- **Sign-in:** the same OIDC flow, opened in the system browser (not a web view) and returned to the app through a universal link (iOS) or app link (Android). Refresh tokens go to the platform's secure storage, never to `localStorage`.
- **Releases:** cut from a commit whose web build is already live in prod. Android builds run on GitHub's Linux runners and upload to Google Play's internal track with the signing key from the `mobile-release` environment. iOS builds need macOS and Xcode. GitHub's macOS runners cost far more Actions minutes on private repositories, so the recommendation is to build iOS releases on the owner's Mac with fastlane until the release pace justifies a runner.
- **Updates are slow and partial:** people keep old versions for weeks. The API exposes `/v1/meta/min-app-version`; an app older than that shows an "update required" screen instead of failing.

## API compatibility

Web apps update in minutes, but mobile apps in people's pockets do not. So:

- An API release may **add** routes, fields and optional parameters. It never removes or renames anything a released client uses.
- A breaking change goes to a new path (`/v2/…`). `/v1` stays until `min-app-version` has moved past every app version that uses it.
- Database migrations follow the same rule: **expand, then contract** (see "Migrations"), which also keeps pons's rollback safe.
- The web app promote step checks the prod API's `/healthz` version first and refuses to ship a web build that needs a newer API than prod runs.

## Three languages, one build

| Language | Use it for | Examples |
| --- | --- | --- |
| TypeScript | Everything by default: web apps, mobile apps, APIs, sites, the AI layer's orchestration | All web apps and APIs, `client`, `server`, `analytics` |
| Python | Work whose best libraries are Python-only: ML, embeddings, evaluation, data processing | An embeddings or document-processing worker on `workers` |
| Rust | CPU-bound or memory-sensitive hot paths | Media or text processing in `engine`, used by an API (napi-rs) and in the browser (WASM) |

| Boundary | How |
| --- | --- |
| Client to API | HTTPS/JSON, `/v1`, generated client from `packages/contracts` |
| Service to service | HTTP/JSON on the Compose network, described in `packages/contracts` |
| Jobs | A queue table in MySQL or PostgreSQL, or HTTP |
| Rust inside an Express API | napi-rs native add-on, built for `linux-arm64-gnu` and the developers' platforms |
| Rust in the web and mobile apps | wasm-bindgen package |

Cross-language types are generated from `packages/contracts` (TypeScript, Pydantic, serde), committed, and checked in CI. Every Python and Rust project has a small `package.json` whose scripts call uv or cargo, so Turborepo orders and caches them like any TypeScript package.

| Check | TypeScript | Python | Rust |
| --- | --- | --- | --- |
| Format and lint | ESLint, Prettier | Ruff | rustfmt, Clippy (`-D warnings`) |
| Types | `tsc --noEmit` (strict) | Pyright (strict) | the compiler |
| Tests | Vitest; Playwright for web end to end | pytest | `cargo test` |
| Dependencies | `pnpm audit`, Renovate | `uv` lock, Renovate | `cargo deny`, Renovate |

## The runtime contract with pons

Every image pons runs (APIs, workers, Python and Rust services) follows the same rules:

| Rule | Detail |
| --- | --- |
| Architecture | `linux/arm64` only (every server is Ampere A1) |
| Base | Pinned by digest. TypeScript: Node slim, `turbo prune --docker`. Python: Python slim with `uv sync --frozen --no-dev`. Rust: built natively on arm64, run on a distroless or slim base |
| User | Non-root; read-only root filesystem where possible; writes only to `/tmp` |
| Port | Listens on `PORT` (default 3000); pons maps it to `127.0.0.1` |
| Health | `GET /healthz` (process up, reports the version) and `GET /readyz` (dependencies reachable); a Docker `HEALTHCHECK`. Workers expose the same on a small side port |
| Metrics | `GET /metrics` in Prometheus format; Caddy never routes it publicly |
| Logs | JSON lines on stdout: `level`, `msg`, `app`, `env`, `request_id`. No secrets, no personal data |
| Shutdown | Handles `SIGTERM`: stops taking work, finishes in-flight requests or jobs within 10 s |
| Migrations | A separate command in the API's image (`<app>-api migrate`), run by pons before the switch; idempotent |
| Config | Environment variables only. No config files baked in, no `.env` in the image |
| Files | Never on local disk: uploads and media go to the media bucket through `platform` |
| Memory | Each image documents its expected memory in its README; pons sets `mem_limit` from it |
| Labels | OCI labels `org.opencontainers.image.source`, `.revision`, `.version` |

**Environment variables pons provides to an API**

| Variable | Example | From |
| --- | --- | --- |
| `APP_ENV` | `prod` / `staging` | pons |
| `CORS_ORIGINS` | `https://peel.appliedintelligent.com,capacitor://localhost,https://localhost` | pons `config.yml` |
| `DATABASE_URL` | `mysql://peel_prod:…@10.10.2.20:3306/peel_prod` | pons |
| `AI_DATABASE_URL` | `postgres://…@<workers>:5432/ai_prod` | pons (APIs that use AI data) |
| `REDIS_URL`, `REDIS_PREFIX` | `redis://peel:…@<workers>:6380/0`, `peel:` | pons, for an app whose `config.yml` entry says `cache: <name>` (pons spec 007) |
| `S3_ENDPOINT`, `S3_REGION`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | `ai-media-prod` | terra outputs and the vault, through pons |
| `OIDC_ISSUER`, `OIDC_AUDIENCE` | `https://auth.appliedintelligent.com/realms/prod`, `peel-api` | pons |
| `KILLBILL_URL`, `KILLBILL_API_KEY`, `KILLBILL_API_SECRET` | internal URL; the tenant's key and secret | pons |
| `POSTHOG_KEY`, `POSTHOG_HOST` | the environment's project key, `https://eu.i.posthog.com` | pons `config.yml` |
| Model provider keys | | pons secrets |
| `LOG_LEVEL` | `info` | pons |

**The cache** (`REDIS_URL`, pons spec 007): one Valkey store per environment on `workers`, a cache only.

- Use `REDIS_URL` as given: it names the login, so the client sends a user name (`AUTH <user> <password>` or `HELLO … AUTH`).
- Start every key and pub/sub channel with `REDIS_PREFIX`; anything else is refused with `NOPERM`.
- Any key may be gone at any time: eviction at the memory ceiling, a restart, a login change. Rebuild from the source of
  truth. Sessions or job queues that must survive need a pons spec first.
- No `SCAN`, `KEYS`, `SELECT`, `FLUSHDB` or `FLUSHALL`: keep track of your own keys, or give them expiries.
- Set expiries where they make sense, reconnect after a dropped connection (nightly at 04:30 UTC with `workers`'
  updates), and keep a few connections per container: the store accepts 256 in all.
- Never log `REDIS_URL`.

An API that needs a new variable says so in its PR; the matching pons PR adds the value. Each API validates its variables at start-up and exits with a clear message if one is missing. Realm and tenant always come from these variables, never from code.

## Migrations

- Each API owns its schema in `apps/<app>/api/migrations/`, plain SQL run by one migration tool for the whole monorepo.
- **Expand, then contract**, as above.
- Migrations run in CI against a throwaway MySQL with the same major version as HeatWave.
- Each product has its own database and user. Products never share tables; they talk through APIs or a queue.

## Versioning and images

- **Versions per deployable** with Changesets (Python and Rust deployables through their thin `package.json`). Web and mobile apps carry the product's version too, so a support question can name the exact build.
- **Image tags:** `fra.ocir.io/<namespace>/fabrica/<name>:<version>` and `:sha-<12 char SHA>`, never reused. pons runs by digest.
- **Builds** run natively on `ubuntu-24.04-arm` with `docker buildx` and a registry layer cache; `trivy image` fails a build with a fixable critical vulnerability; images carry an SBOM and provenance.
- **Only changed deployables are built**, as Turborepo decides.

## Analytics

| Layer | Tool | Where | fabrica's part |
| --- | --- | --- | --- |
| Site traffic | Google Analytics 4 | Company site and blogs only | The tag through `packages/analytics`, a consent banner, one measurement id per site in the site's config |
| Product use | PostHog Cloud EU (`prod`, `staging` projects) | Web apps, mobile apps, APIs | `packages/analytics` and the tracking plan |
| Business | Grafana (pons) | MySQL and Kill Bill | Keep tables queryable: clear status columns and timestamps |

**Google Analytics on the sites**

- Loaded only on production builds; preview builds load nothing (or a separate test property), so the numbers stay clean.
- **Consent first:** Google's Consent Mode starts with analytics storage denied, and the banner turns it on only when the visitor agrees. GA sets cookies, so this is needed for visitors from the EU and UK, and is good practice everywhere.
- The site's Content Security Policy allows Google's tag and collection domains.
- GA is not used inside the products: product questions need user-level funnels that PostHog answers and GA does not.

**PostHog in the products** (`packages/analytics`)

- **One typed tracking plan** (`events.ts`): every event name and its properties. A wrong event or property fails `tsc`. Exported as JSON Schema to `packages/contracts`, so Python and Rust services send the same shapes.
- **Wrappers:** `posthog-js` in web and mobile apps (it runs inside Capacitor's web view), `posthog-node` in the APIs, PostHog's Python SDK in Python services. Products never import PostHog directly.
- **Names:** `object_verb` in snake_case, past tense: `trim_exported`, `subscription_started`.
- **Events that must be exact are sent by the API** (sign-up, subscription, payment, export finished), not by the client, because ad blockers drop client events.
- **Personal data:** identify people only by their internal user id (the Keycloak subject). No email, name, phone or free text in properties. Session replay is off; if turned on later, every input is masked.
- **Environments:** the key comes from `config.json` (clients) or `POSTHOG_KEY` (APIs). Staging never sends to prod.
- **Volume:** the free tier is 1 million events a month. High-volume events are sampled or not tracked.

## Sites and blogs (Cloudflare Pages)

| Site | Pages project | Domain |
| --- | --- | --- |
| Company website | `site` | `www.appliedintelligent.com` (planned) |
| Blog 1 | `blog-1` | `blog.appliedintelligent.com` (planned) |
| Blog 2 | `blog-2` | label to be decided |

The projects do not exist yet; terra creates them, with the web apps' projects, in spec 008 PR 2b once the owner settles the site and blog domains.

- Built with Vite and TanStack Start, prerendered to static HTML, using `tokens` and `ui` so the sites match the products. If Start's prerendering falls short for the blogs, Vite with a static-site plugin is the fallback.
- Uploads are direct (`wrangler pages deploy`). Pages' Git integration is ruled out because terra allows no dashboard connections.
- **Staging = preview:** every merge to `main` uploads with `--branch preview`; each PR can upload its own preview.
- **Production:** the owner starts `sites.yml` with `promote`, which uploads the same build output to the production branch.

## CI/CD

| Workflow | Trigger | What it does |
| --- | --- | --- |
| `checks.yml` | Every PR and push | Install (pnpm, uv, cargo); `turbo run lint typecheck test build` for affected projects; contracts up to date; migration tests against MySQL; Playwright against a local build of changed web apps; Dockerfile lint; secret scan (gitleaks); changeset present when a deployable changed |
| `release.yml` | Push to `main` | Applies changesets; builds and pushes images for changed APIs, workers and services; opens or updates the pons staging PR (through `fabrica-release`); builds changed web apps once and uploads them to their `-staging` Pages projects (`web-staging` environment) |
| `promote.yml` | Manual, from `main`; input: products | Opens the pons PR moving those APIs' digests to prod. When prod's API reports the needed version, uploads the same web builds to the prod Pages projects (`web-prod` environment) |
| `mobile.yml` | Manual, from `main` or a release tag; inputs: product, platform, flavour | Android: build, sign, upload to Google Play's internal track (`mobile-release` environment). iOS: see "Mobile apps" |
| `sites.yml` | PR (branch preview), push to `main` (preview), manual `promote` (production) | Builds the changed sites and uploads them to Pages |
| `deps.yml` | Weekly | Renovate PRs for npm, Python, Cargo, Capacitor plugins, base images and actions |

**GitHub environments:** `release` (registry token, App key; `main` only), `web-staging` (Pages token; `main` only), `web-prod` (Pages token; `main` only), `sites-preview` (Pages token; all branches), `sites-prod` (Pages token; `main` only), `mobile-release` (Android signing key, Play and App Store credentials; `main` and tags only). Workflows have read-only `contents` permission by default, and third-party actions are pinned by commit.

**PR checks are the only gate before staging.** A merge reaches staging within minutes, so `main` must always be deployable.

## Local development

- `pnpm dev` runs a product's web app (Vite dev server) and API together against a local Compose stack (`tooling/dev/compose.yml`: MySQL, PostgreSQL with pgvector, MinIO, Keycloak with test realms). Local data only; no prod or staging credentials on a laptop.
- `pnpm cap run android` / `ios` runs the mobile app on an emulator or device against the local API.
- Python services run with `uv run`, Rust ones with `cargo run`.
- The dev server (`code.appliedintelligent.com`, T3 Code; `vscode.appliedintelligent.com`, VS Code in the browser) can run the web and API stack within its 6 GB. Mobile builds need a laptop.
- Analytics are off locally unless a staging key is set on purpose.

## Conventions

- TypeScript strict mode; shared configs from `packages/config`. Python with type hints and Pyright strict. Rust with Clippy warnings as errors.
- Changesets carry the release notes.
- PR titles say what users get: "Peel: export trims as MP4".
- Every new product ships with its `web`, `api` (with `/healthz`, `/readyz`, `/metrics`, migrations, expected memory), its events in the tracking plan, a pons PR (both `versions.yml` files, Caddy routes, CORS origins) and a terra PR (API hostnames, Pages projects).
- Secrets never go in the repository, images, web bundles or build arguments. Anything in a web or mobile bundle is public.

## Build order

- [ ] **1. Monorepo skeleton.** pnpm, Turborepo, `packages/config`, uv and Cargo workspaces wired in; `checks.yml`.
  Done when: `turbo run lint typecheck test build` passes in CI on empty TypeScript, Python and Rust projects.
- [ ] **2. A hello-world product.** `web` (Vite, TanStack Router and Query), `api` (Express with `packages/server`), `contracts`, `client` with OIDC sign-in, runtime `config.json`.
  Done when: locally, the web app signs in through Keycloak and calls the API; the API image passes `/readyz`.
- [ ] **3. Registry, staging and Pages.** Registry, API hostnames and Pages projects (linked terra changes); `release.yml`.
  Done when: a merge deploys the API to staging through pons and the web app to `<app>-staging`, and they work together.
- [ ] **4. Promotion and rollback.** `promote.yml`; the API to prod first, then the same web build to `<app>`; a rollback drill.
- [ ] **5. Analytics.** `packages/analytics`, tracking plan, PostHog in web and API.
  Done when: a staging event shows only in PostHog's staging project, without personal data.
- [ ] **6. Design system.** `tokens`, `ui`, `patterns`.
- [ ] **7. Sites on Pages** with Google Analytics and the consent banner (after terra creates the projects).
  Done when: `promote` publishes to the custom domain, and GA records a visit only after consent.
- [ ] **8. Products.** Peel, Relay, Errand and Trim, one at a time, through steps 3–4.
- [ ] **9. Mobile.** The first product's Capacitor app, staging flavour to the stores' testing tracks, then prod; `min-app-version` in place before the first public release.
- [ ] **10. First Python and first Rust deployable,** when a product needs one, each with its ADR.
- [ ] **11. AI layer and engine core,** extracted from the first product that needs them.
- [ ] **12. Keycloak theme,** when a branded login is wanted.

## Risks and open questions

| Risk | Effect | What we do |
| --- | --- | --- |
| An API change breaks installed mobile apps | Errors for people who have not updated | Additive changes only; `/v2` for breaking ones; `min-app-version` gate |
| A web build ships before its API | Broken screens in prod | `promote` checks the prod API version first |
| Free-plan Actions minutes run out (arm64 and macOS runners) | No releases | Build only what changed; caches; iOS builds on the owner's Mac |
| Something secret ends up in a web or mobile bundle | Leaked credential | Lint rule: client code cannot import server packages; only public keys in `config.json` |
| Three toolchains slow everyone down | Slower changes | TypeScript by default; Python and Rust only with an ADR; one `turbo` command |
| Contracts drift between languages | Runtime errors | Generated types, checked in CI |
| Analytics collects personal data, or GA runs without consent | Privacy and legal exposure | Typed tracking plan; ids only; Consent Mode with storage denied by default |
| Pages token is account-wide | A leaked token can change any Pages project | Only in its environments; rotated yearly by terra |

**Still open**

1. The site and blog domains (also unblocks terra spec 008 PR 2b).
2. What each product needs: worker, AI PostgreSQL, Kill Bill billing, native mobile features.
3. iOS builds: the owner's Mac with fastlane (recommended to start), GitHub macOS runners, or a mobile CI service.
4. The analytics consent and privacy policy (cookie banner wording, which regions), before GA and PostHog go live.

## Sources

- [Vite](https://vite.dev/)
- [TanStack Router](https://tanstack.com/router/latest) and [TanStack Query](https://tanstack.com/query/latest)
- [TanStack Start: static prerendering](https://tanstack.com/start/latest/docs/framework/react/static-prerendering)
- [Express](https://expressjs.com/)
- [Capacitor](https://capacitorjs.com/docs)
- [Google Analytics 4](https://developers.google.com/analytics/devguides/collection/ga4) and [Consent Mode](https://developers.google.com/tag-platform/security/guides/consent)
- [PostHog Cloud EU](https://posthog.com/eu) and [pricing](https://posthog.com/pricing)
- [Cloudflare: Pages direct upload with Wrangler](https://developers.cloudflare.com/pages/get-started/direct-upload/)
- [Cloudflare: Pages headers](https://developers.cloudflare.com/pages/configuration/headers/) and [redirects](https://developers.cloudflare.com/pages/configuration/redirects/)
- [pnpm workspaces](https://pnpm.io/workspaces), [Turborepo `prune`](https://turborepo.com/docs/reference/prune), [Changesets](https://github.com/changesets/changesets)
- [uv workspaces](https://docs.astral.sh/uv/concepts/projects/workspaces/), [Cargo workspaces](https://doc.rust-lang.org/cargo/reference/workspaces.html), [napi-rs](https://napi.rs/)
- [GitHub: arm64 standard runners in private repositories (Jan 2026)](https://github.blog/changelog/2026-01-29-arm64-standard-runners-are-now-available-in-private-repositories)
- [Oracle Cloud Free Tier (500 GB Container Registry storage)](https://cloud.oracle.com/free)
- pons build guide (deploys, `versions.yml`, secrets) and terra build guide (servers, buckets, Pages projects)
