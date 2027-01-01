# Regression Guard Tests

These tests are **lint-style regression guards**, not ordinary unit tests.
They read files from the repository as text and assert that each one
satisfies a repo-wide invariant, so they add almost no coverage. They live
apart from the rest of `src/test/`, which holds test infrastructure (setup,
providers, mocks, utilities).

## Guards in this directory

- **`no-process-env.test.ts` (FE-02)** forbids `process.env.*` in any
  frontend browser source outside a tiny allowlist. Browser code must use
  `import.meta.env.VITE_*` so Vite can do build-time substitution.

- **`no-legacy-gradient.test.ts` (FE-05)** forbids the Tailwind v3 legacy
  `bg-gradient-to-*` class prefix in frontend source. Tailwind v4 uses
  different gradient syntax; this guard catches stray v3-era classnames
  surviving migration.

- **`extension-content-type.test.ts` (QUAL-06)** parses every `fetch(...)`
  call site in `chrome-extension/src/**/*.ts` and asserts POST bodies
  either set `Content-Type: application/json` or send `FormData`. Required
  because FastAPI 0.132+ strictly rejects typeless POST bodies.
  Its path currently resolves to `frontend/chrome-extension`, which does not
  exist, so it checks no files until that is fixed.

- **`canonical-redirect-wiring.test.ts`** reads the Terraform files and
  checks that they match the redirect marker the frontend exports from
  `src/lib/canonicalRedirect`.

## Running

These guards run as part of `npm run test:run`. A guard failure means a repo
invariant was violated; fix the offending source file (or deliberately
update the allowlist + guard test together in the same commit).
