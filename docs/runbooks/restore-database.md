# Restore database backup

Arrange a maintenance window and identify the backup timestamp, PostgreSQL version and matching audio/object-storage snapshot. Stop writers. Preserve the current database before recovery. Confirm the acceptable loss of writes since the backup with the operator.

Use PostgreSQL 16 client tools. Obtain credentials securely through a libpq service/password file, not committed commands. Set `SOURCE_DB` and `RESTORE_DB` to libpq connection service names; RESTORE_DB must identify a new, empty isolated database, never the live one.

```bash
pg_dump --dbname="service=$SOURCE_DB" --format=custom --file=backup.dump
pg_restore --list backup.dump
pg_restore --dbname="service=$RESTORE_DB" --exit-on-error --no-owner --no-acl backup.dump
```

Protect the dump as sensitive user data. The database operator must provision roles/grants for the restored database. Point an isolated API at it, check Alembic revision compatibility, row counts, representative attempts and audio references. Restore matching private audio separately; database dumps do not contain audio files.

Only after validation, switch application DATABASE_URL to the recovered database and restart services. Verify readiness, login, catalog and results before reopening writes. Retain the previous database for recovery and record validation, backup timestamp and cutover time. Do not automatically run destructive `--clean` restores against live data.
