# Cursor implementation task — SF Ops

Read `SF_Ops_Configuration_Management_Spec.md` in full. Implement the approved direction incrementally in the existing `nardo-kong/SF-Admin` repository, not as a standalone demo. First inspect the actual checkout, record commit SHA, map existing UI/API/export/auth/data paths and run baseline tests. Treat the specification as product requirements; proposed module names and endpoints may be adapted to repository conventions with documented rationale.

Preserve dark/violet UI, collapsible left navigation and existing right Assistant panel. Do not develop new chatbot functionality or break legacy routes. Replace main navigation with Home, Configuration Generation, Configuration Comparison, Configuration Cleanup. Permission is the only enabled type; EC is a disabled future placeholder. Reuse existing tables and extraction logic where appropriate.

Follow phases P0–P5 and acceptance criteria. Prioritize genuine structured snapshots, immutable workbook versions, persistent jobs and deterministic comparison. Never infer missing historical data as removed. Verify actual SF role assignment, inactive status, group references, delete/recreate capabilities and background credentials. If unavailable, expose explicit unsupported states and report blockers; never simulate success in production. Do not execute destructive SF calls without explicit approval and authorized sandbox. Keep production write flag disabled pending approval.

Before final handoff, run lint/typecheck/build, backend tests and browser E2E; capture and inspect screenshots. Provide implementation summary, changed files, migration/deployment instructions, test evidence, capability matrix, unresolved decisions and deviations. Do not push or deploy unless explicitly requested.
