# Configuration management — deployment

## Data directory

Immutable versions, comparison workbooks, and `sf_ops.sqlite` live in:

- `data/configuration/` by default
- or `SFADMIN_CONFIGURATION_DIR` when set

Mount this path as a Docker volume. Do not put it on an ephemeral container filesystem.

`docker-compose.yml` already defines `sfadmin-configuration:/app/data/configuration`.

## Environment

| Variable | Default | Purpose |
|---|---|---|
| `SFADMIN_CLEANUP_WRITES` | off | Enables live delete/restore. Keep off in production until approved. |
| `SFADMIN_CONFIGURATION_DIR` | `data/configuration` | SQLite + artifacts root. |
| `SFADMIN_WORKER_ID` | `local-1` | Job lease owner id. |
| `SF_OAUTH_CLIENT_ID` / `SF_OAUTH_PRIVATE_KEY_PATH` / … | unset | Persistent OAuth for scheduled generation. Alternative: `.configure/sf_oauth.json`. |

Scheduled jobs are **unavailable** until OAuth is configured. Console login is a local demo account (`demo` / `demo` by default, or `SFADMIN_DEMO_USERNAME` / `SFADMIN_DEMO_PASSWORD`). Extra accounts: copy `.configure/local_users.example.json` to `.configure/local_users.json`, or `POST /api/auth/users` while signed in. Local passwords are never sent to SuccessFactors; live SF calls use the server OAuth credential.

## Worker

A background thread starts with the FastAPI lifespan. It:

1. Enqueues due schedules (catch-up once, records `missed_count`)
2. Claims queued jobs under a lease
3. Publishes versions atomically (`os.replace` of a staging directory)

Restart-safe: queued jobs persist in SQLite. Run Now jobs that lose in-memory session credentials fail with `credentials_unavailable` rather than storing passwords.

## Cleanup

Scan is always a live SuccessFactors read. Delete archives the group definition first; if archive insert fails the group is not deleted. Role history has no restore.
