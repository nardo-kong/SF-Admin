# SF Ops capability matrix (P0 / P5)

Recorded against repository SHA `6182738face2dc6c7e8b569ac376968ee0061346` plus this configuration-management implementation. SuccessFactors entity names were verified against sibling `sf-odata` notes and existing extractors; no production destructive calls were made.

| Capability | Status | Evidence / implementation | Notes |
|---|---|---|---|
| Permission groups | **Supported** | `DynamicGroup` + `getExpandedDynamicGroupById` + `getUsersByDynamicGroup`; reuses `sf_permission_export` | Membership coverage recorded per group. |
| Role settings | **Supported** | `PermissionRole` / `RBPRole` + permission flatten from `sf_rbp_matrix_export`; role IDs kept | No OData role status field. |
| Role assignment | **Supported (new)** | `RBPRule` + `accessGroups` / `targetGroups` | Assignment *names* are not exposed by OData; rows keyed by `ruleId`. |
| User–role relation | **Derived / partial** | Access-group members at capture time | Not effective permission. Missing membership → partial coverage; never live-substituted in comparison. |
| Inactive role | **Derived** | Zero assignments with `RBPRule.status` Active | Not “zero active users”. |
| Comparison | **Supported** | Local/sync on stored snapshots, stable IDs | Missing component = Not captured, never Removed. Same version / cross-tenant rejected. |
| Scheduling | **Gated** | Recurrence + worker + OAuth credential | Unavailable until `.configure/sf_oauth.json` or `SF_OAUTH_*`. Run Now uses the live browser session and does not store passwords. |
| Group cleanup scan | **Supported (read)** | Live extract + eligibility | Empty groups and dynamic groups excluded. Unknown/partial membership excluded. |
| Role cleanup scan | **Supported (read)** | Derived inactive | Restore not offered. |
| Delete / restore | **Blocked by default** | `SFADMIN_CLEANUP_WRITES` (off). OData `DELETE DynamicGroup` / `RBPRole` and `POST DynamicGroup` implemented behind the flag | Delete/recreate APIs were **not** executed against production. Original ID restoration is unverified; restore records whatever ID SF returns. |
| RBAC | **Absent** | Authenticated principal + write flag | No role model in SF-Admin; writes cannot be hidden by UI alone. |
| Docker persistence | **Required** | `data/configuration` volume | SQLite + immutable artifacts. |

## Auth

- Login session: in-memory `SFCredentials`, 8h TTL, cookie. Lost on restart.
- OAuth SAML bearer: persistent service credential for scheduled jobs when configured.
- Cleanup writes: flag defaults off. Do not enable against production without explicit approval.

## Deviations from proposed module names

API prefix is `/api/configurations` (spec). Persistence lives under `app/configuration/` and `data/configuration/` rather than a separate service. Comparison is synchronous (CPU) and returns 200; SF-bound generation/scan return 202.
