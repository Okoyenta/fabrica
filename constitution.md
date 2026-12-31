# fabrica Constitution

fabrica is the apps monorepo of Applied Intelligent. It holds the products (Peel, Relay, Errand,
Trim), each made of a web app, an API, optional workers and mobile apps; the company site and blogs;
and the shared packages they are built from. Its output is artifacts: Docker images for the APIs
and workers (deployed by `pons`), static builds uploaded to Cloudflare Pages, and mobile builds for
the app stores. Servers, networks, DNS and buckets belong to `terra`; running software on servers
belongs to `pons`.

## Core Principles

### I. TypeScript First, Other Languages by Decision

- TypeScript MUST be the default for web apps, mobile apps, APIs, sites and shared packages, in
  strict mode.
- Python MAY be used for AI, ML and data work whose best libraries are Python-only; Rust MAY be used
  for CPU-bound or memory-sensitive hot paths. Each new use of Python or Rust MUST be justified in
  an ADR stating why TypeScript is not enough.
- No other language MAY be introduced without an ADR and an amendment to this constitution.
- Every project, whatever its language, MUST be part of the single Turborepo graph, so one command
  lints, type-checks, tests and builds the whole repository.

Rationale: one main language keeps a small team fast; the others are tools for specific jobs, not
habits.

### II. Contracts at Every Boundary

- Every API MUST be described in OpenAPI in `packages/contracts`. Clients (web, mobile, other
  services, any language) MUST use types and clients generated from it; hand-written duplicates of
  contract types are not allowed.
- Generated code MUST be committed, and CI MUST fail when it is out of date.
- Languages meet only at defined boundaries (HTTP/JSON, a job queue, napi-rs add-ons, WASM
  packages), never by reading each other's source.
- Every image MUST follow the runtime contract with pons (arm64; `PORT`; `/healthz`, `/readyz`,
  `/metrics`; JSON logs on stdout; `SIGTERM` handling; configuration by environment variables only;
  a migration command; documented memory).

Rationale: explicit contracts are what let three languages, two repositories and installed mobile
apps change without breaking each other.

### III. Compatible by Default

- An API release MUST only add: new routes, new optional fields and parameters. It MUST NOT remove
  or rename anything a released web or mobile client uses.
- Breaking changes MUST go to a new versioned path (`/v2/…`); the old version stays until the
  minimum supported app version (`/v1/meta/min-app-version`) has moved past every client using it.
- Database migrations MUST be backward compatible with the previous release (expand, then
  contract), so pons can always roll back by reverting a version.
- An API MUST be live in an environment before a web or mobile build that needs it is released
  there; the promote workflow MUST check this.

Rationale: web apps update in minutes, mobile apps in weeks, and rollback must always be possible.

### IV. Build Once, Promote the Same Artifact

- An API or worker image MUST be built once per commit and promoted from staging to prod by digest.
  It MUST NOT be rebuilt for prod.
- A web app MUST be built once and read its environment from a runtime `config.json`; staging and
  prod uploads MUST be the same bundle with a different `config.json`.
- Sites promoted to production MUST be the build output already published as the preview.
- Mobile releases MUST be cut from a commit whose web build and API are already live in prod.
- Image tags MUST never be reused.

Rationale: what was tested is exactly what ships.

### V. Secrets Stay Out of Code and Bundles

- No secret MAY appear in the repository, an image, a build argument, a web or mobile bundle, a log
  or a CI summary.
- Everything shipped to a browser or a phone is public. Client code (`web`, `mobile`, `client`,
  `ui`) MUST NOT import server packages (`server`, `platform`), enforced by lint; `config.json` MAY
  hold only public values (URLs, client ids, public analytics keys).
- APIs MUST receive their secrets as environment variables from pons and MUST validate their
  configuration at start-up.
- Sign-in MUST use OpenID Connect with PKCE against the shared Keycloak; access tokens are sent as
  bearer tokens; mobile refresh tokens live in the platform's secure storage. Realm and tenant MUST
  come from configuration, never from code.
- Each API MUST allow CORS only for its own web origin and the Capacitor origins.
- CI MUST scan for secrets on every pull request; a credential that is exposed is rotated first.

Rationale: a leaked bundle or image must not open anything.

### VI. Privacy-Respecting Analytics

- Product events MUST be declared in the typed tracking plan in `packages/analytics`; products MUST
  NOT call PostHog or Google Analytics directly.
- Events MUST identify people only by their internal user id. Emails, names, phone numbers and free
  text MUST NOT be sent as properties. Session replay stays off unless an ADR turns it on with every
  input masked.
- Events that must be exact (sign-up, payment, subscription) MUST be sent by the API, not the
  client.
- Google Analytics runs only on the company site and blogs, only on production builds, and MUST NOT
  set analytics cookies before the visitor consents (Consent Mode, storage denied by default).
- Staging and local builds MUST NOT send events to prod's analytics projects.

Rationale: we need to learn from use without collecting what we would not want leaked.

### VII. Tested, and `main` Always Deployable

- Every merge to `main` reaches staging within minutes, so `main` MUST always be deployable.
- Every pull request MUST pass lint, type checks, unit tests and builds for every affected project,
  in every language.
- Every API change MUST be covered by tests at the HTTP level; every migration MUST run in CI
  against a throwaway MySQL of the same major version as prod.
- Each product's critical paths (sign-in, the main task, payment where present) MUST have
  Playwright end-to-end tests that run before a prod promotion.
- A failing or flaky test MUST be fixed or removed with an issue; it MUST NOT be skipped silently.

Rationale: the PR checks are the only gate before staging.

### VIII. One Design System

- Every user interface (web apps, mobile apps, sites, the Keycloak theme) MUST be built from
  `packages/tokens` and `packages/ui`. One-off colours, spacing or components outside them need a
  reason in the PR.
- Interfaces MUST meet WCAG 2.2 AA: keyboard reachable, labelled, sufficient contrast, respecting
  reduced motion.
- Web apps and sites MUST work on mobile screen sizes, because the same web app is the mobile app.

Rationale: one system makes every product look like one company and keeps accessibility in one
place.

### IX. Lean and Cost-Aware

- Images MUST be `linux/arm64`, slim, and pinned by base image digest; each documents its expected
  memory, because two 6 GB servers carry prod and staging.
- Static work belongs on Cloudflare Pages, not on the servers.
- CI MUST build and test only what changed, and use caches; Actions minutes (arm64 and especially
  macOS) are a budget.
- Any change that adds or can add spend (a paid SaaS tier, store fees, more CI minutes than the
  plan includes, a heavier image that forces a bigger server) MUST state the monthly cost in its
  spec and PR.
- Free tiers (Pages, PostHog's free events, OCI registry storage) are preferred; high-volume events
  are sampled.

Rationale: the company runs on the founder's own money; cost is a design constraint.

### X. Observable by Default

- Every API, worker and service MUST expose `/healthz` (with its version), `/readyz` and `/metrics`,
  and log JSON lines with `level`, `msg`, `app`, `env` and `request_id`.
- Logs MUST NOT contain secrets or personal data.
- A new deployable MUST NOT be released without its health, metrics and the pons PR that adds its
  alert rule.

Rationale: pons can only watch what fabrica makes visible.

### XI. Clear Boundaries

- fabrica owns code and artifacts: web apps, APIs, workers, mobile apps, sites, packages, images,
  Pages uploads, store uploads, version PRs into pons.
- fabrica MUST NOT log in to servers, deploy to them, or hold server, database admin or vault
  credentials; images reach servers only through a version PR in pons.
- fabrica MUST NOT create or change cloud resources; a new hostname, Pages project, bucket or
  registry repository is a linked terra change.
- For hosted sites only (websites that are not our products, pons's `environments/prod/sites.yml`), fabrica's
  workflow `hosted-sites`, started by pons, makes and deletes the Pages projects named `site-*`. Code of such
  a site MUST run only in a job that holds no credential.
- A change to a contract with pons (environment variables, ports, health paths, CORS origins) or
  with terra (hostnames, Pages projects) MUST link the matching PR in the other repository.

Rationale: if it is the product, it is fabrica; if it runs it, it is pons; if it is rented, it is
terra.

### XII. Simplicity

- Build the smallest thing that meets the spec. Shared code is extracted into a package when a
  second product needs it, not before.
- No microservices inside a product without a measured need: one API per product, plus a worker
  when background work exists.
- Every new dependency MUST earn its place; prefer the platform and the libraries already chosen
  (Vite, React, TanStack, Express, Capacitor).
- Every addition MUST name the problem it solves in its spec.

Rationale: a solo team's scarcest resource is attention.

## Technical Constraints

| Area | Rule |
|---|---|
| Monorepo | pnpm workspaces (pnpm via Corepack, pinned in `packageManager`) and Turborepo; uv workspace for Python; Cargo workspace for Rust |
| Runtimes | Node.js LTS pinned in `.nvmrc`; Python pinned in `.python-version`; Rust pinned in `rust-toolchain.toml` |
| Web apps | Vite, React, TanStack Router, TanStack Query; static single-page apps on Cloudflare Pages; runtime `config.json` |
| Sites and blogs | Vite with TanStack Start, prerendered to static HTML, on Cloudflare Pages |
| APIs | Express on Node.js, TypeScript, versioned routes (`/v1`), OpenAPI in `packages/contracts` |
| Mobile | Capacitor wrapping the product's web build; `staging` and `prod` flavours with separate bundle ids |
| Python / Rust | FastAPI, Ruff, Pyright, pytest / Axum, Clippy, rustfmt, napi-rs, wasm-bindgen |
| Images | `linux/arm64`, built natively on arm64 runners, pushed to the OCI Container Registry, tags `<version>` and `sha-<12>`, scanned with `trivy image`, SBOM and provenance attached |
| Auth | OpenID Connect with PKCE against `auth.appliedintelligent.com` (realms `prod`, `staging`); bearer tokens |
| Analytics | PostHog Cloud EU (`prod`, `staging`) for products; Google Analytics 4 for the site and blogs, with consent |
| URLs | Web `<app>` and `<app>-staging`; API `<app>-api` and `<app>-api-staging` under `appliedintelligent.com` |
| Versioning | Changesets per deployable |
| Checks | ESLint, Prettier, `tsc`, Vitest, Playwright; Ruff, Pyright, pytest; rustfmt, Clippy, `cargo test`, `cargo deny`; contract freshness; migration tests; gitleaks |
| Decisions | ADRs in `docs/adr/NNNN-title.md`: context, options, decision, consequences |

## Development Workflow

Work follows Spec Kit: `/speckit.specify` → `/speckit.clarify` → `/speckit.plan` →
`/speckit.tasks` → `/speckit.implement`. One coherent capability per spec and per PR (for example
sign-in, then one product feature); each released to staging and checked before the next begins.

**Every spec MUST state:** the products and parts affected (web, API, worker, mobile, site,
packages), any API or schema change and its compatibility, new environment variables, analytics
events added, the memory impact of images, the monthly cost impact, and any linked pons or terra
change.

**Constitution Check (gate in every plan):**

1. TypeScript, or an ADR for Python or Rust; part of the Turborepo graph (I)
2. Contracts updated and generated; runtime contract kept (II)
3. API and schema changes additive; release order stated (III)
4. Built once; promoted by digest or same bundle (IV)
5. No secrets in code, images or bundles; client/server separation; auth and CORS rules kept (V)
6. Events in the tracking plan; no personal data; consent for GA (VI)
7. Tests at the right levels; migrations tested; `main` stays deployable (VII)
8. Built from tokens and ui; accessible (VIII)
9. arm64, lean images, memory documented; cost stated (IX)
10. Health, metrics and logs in place (X)
11. Nothing that belongs to pons or terra; contract changes linked (XI)
12. Smallest solution; problem named (XII)

A plan that fails a gate MUST either change or record the exception and its reason in the plan's
Complexity Tracking section.

**Definition of done for every task list:**

- `checks.yml` passes for every affected project in every language; no new high or critical
  findings from `trivy image` or the dependency audits.
- Contracts and generated clients are current; the changeset is present.
- The change runs in staging (API through pons, web on its `-staging` Pages project) and its
  end-to-end tests pass there.
- Tracking plan, READMEs (including expected memory) and the build guide updated where behaviour
  changed.
- Linked pons or terra PRs exist and are referenced.

### Agent Working Agreements

- Local builds, tests, lint and preview uploads from a PR branch are always allowed. Promoting to
  prod, uploading to the production Pages projects, submitting to an app store, or opening a prod
  version PR in pons MUST NOT happen without the owner's explicit approval for that specific
  release.
- Agents MUST NOT read, print or commit secrets, signing keys, store credentials, tokens or `.env*`
  files. If a needed value is missing, ask.
- Agents MUST NOT add a language, framework or large dependency without the ADR or spec decision
  this constitution requires.
- When summarising work, report what changed per product and part, the tests run and their results,
  and anything unexpected. State plainly what was verified and what was not.
- If a task turns out to need a pons or terra change first, stop and say so rather than widening
  the scope.

## Governance

- This constitution overrides other practices in this repository. Specs, plans and tasks MUST
  comply. Where fabrica meets pons or terra, each repository's constitution governs its own side of
  the contract.
- Amendments are made by pull request that edits this file, explains the reason, and updates
  dependent templates.
- Versioning follows semantic versioning: MAJOR for removing or redefining a principle, MINOR for
  adding a principle or section, PATCH for wording and clarifications.
- Compliance is reviewed in every plan's Constitution Check and in every PR review.
- Exceptions are allowed only when recorded with their reason and an end date or trigger for
  removal.

### Active Exceptions

| Rule | Exception | Reason | Ends when |
|---|---|---|---|
| VII: changes reach `main` only after review | `main` has no branch protection; merging only after `checks` passes is the owner's discipline. Production releases are approved by the owner starting `promote.yml`, `sites.yml promote` or `mobile.yml` by hand on `main` | GitHub's free plan has neither required reviewers nor branch protection on private repositories | the repository moves to a GitHub plan that allows them; then protect `main` and add the owner as reviewer on `web-prod`, `sites-prod` and `mobile-release` |
| IX: CI builds run in GitHub Actions | iOS release builds run on the owner's Mac with fastlane, outside CI | GitHub's macOS runners use far more of the free plan's minutes | release volume justifies a macOS runner or a mobile CI service |

**Version**: 1.1.0 | **Ratified**: 2026-12-12 | **Last Amended**: 2026-12-31
