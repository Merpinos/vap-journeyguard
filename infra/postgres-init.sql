-- Least-privilege role bootstrap for JourneyGuard (Section 19)
-- Executed automatically on first PostgreSQL container boot.
-- Schema and table grants are applied by Alembic revision jg_0001_schema.py.

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'jg_app') THEN
    CREATE ROLE jg_app LOGIN PASSWORD 'change_me';
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'jg_sim') THEN
    CREATE ROLE jg_sim LOGIN PASSWORD 'change_me';
  END IF;
END
$$;
