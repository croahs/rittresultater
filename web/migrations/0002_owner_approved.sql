-- Saved numbers from a new owner stay hidden from others until the site owner approves that owner
-- (approval commands: functions/api/power.ts). Owners that exist when the column is added are approved.
-- Apply with: pnpm dlx wrangler d1 migrations apply rittresultater --remote
--
-- server/lib.ts tables() does the same on first use if this has not been applied. If it got there
-- first, this fails with "duplicate column name: approved"; the work is then already done, so record
-- the migration as applied instead:
--   pnpm dlx wrangler d1 execute rittresultater --remote --command "INSERT INTO d1_migrations (name) VALUES ('0002_owner_approved.sql')"

ALTER TABLE owner ADD COLUMN approved INTEGER NOT NULL DEFAULT 0;
UPDATE owner SET approved = 1;
