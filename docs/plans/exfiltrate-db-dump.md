# Plan: Move Sample DB Dump & Backups to Private `airial-db` Repo

Branch `exfiltrate-db-dump`.

## Goal
Slim down `airial-core-infrastructure` for publication by moving the sample PostgreSQL dump (`pct_b`), SpiceDB backup (`backup.zed`), and container init scripts (`restore.sh`, `bootstrap.sh`) into the adjacent private `airial-db` repository, while keeping local development working via a single `local_db -> ../airial-db` symlink.

## Changes
1. **Separate public vs. private DB assets**:
   - Move `pct_b/`, `restore.sh`, `bootstrap.sh`, and `backup.zed` into `../airial-db/`.
   - Keep public schema/test assets (`migrations/`, `test_seed.sql`) in `db_utils/`.
2. **Symlink & CI wiring**:
   - Ignore `local_db` in `.gitignore` and link `ln -s ../airial-db local_db` locally so `development.compose.yml` and `bootstrap-dev.compose.yml` mounts continue to resolve.
   - Update `.gitlab-ci.yml` to load `db_utils/test_seed.sql`.
3. **Documentation & skills**:
   - Update `README.md`, `AGENTS.md`, `docs/getting-started.md`, `docs/database-and-auth.md`, `.agents/skills/airial-dev-stack/SKILL.md`, and `.agents/skills/db-migrations/SKILL.md` to reference `db_utils/` for migrations/test seeds and document the `local_db -> ../airial-db` symlink for local dev.

## Acceptance Criteria
- [x] `pct_b/`, `backup.zed`, `restore.sh`, and `bootstrap.sh` moved out of this repo into `../airial-db/`.
- [x] `db_utils/` retains `migrations/` and `test_seed.sql`, and `.gitlab-ci.yml` points to `db_utils/test_seed.sql`.
- [x] `local_db` is gitignored and symlinked to `../airial-db`.
- [x] Docs and agent skills reflect the `db_utils/` and `local_db -> ../airial-db` layout.
