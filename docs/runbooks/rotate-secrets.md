# Rotate secrets

Inventory consumers using [README configuration](../../README.md) and MASTER_CONTEXT §13. Generate new independent secrets in the deployment secret manager; never print values into logs or commit them.

For provider, storage and database credentials: create replacement credentials where overlap is supported, update every consumer, restart services, verify access, then revoke the old credential. For database passwords coordinate PostgreSQL and DATABASE_URL changes. Test readiness after rollout.

JWT_SECRET rotation invalidates existing access and refresh tokens: announce reauthentication, update all API replicas consistently and verify new login. ADMIN_API_KEY rotation requires simultaneous reviewer/client updates. AUDIO_URL_SECRET rotation invalidates outstanding local signed URLs; verify newly issued audio URLs and range playback. These implementations do not promise dual-key grace periods.

Rotate LLM_API_KEY, TTS_API_KEY, ASR_API_KEY, S3_ACCESS_KEY/S3_SECRET_KEY and LANGFUSE keys with their respective providers when used. If verification fails, retain/reinstate the old credential only if it is not compromised. Record completion and revocation timestamps without secret values.
