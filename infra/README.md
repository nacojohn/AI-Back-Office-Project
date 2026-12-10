# Infrastructure

Deploy scripts arrive in Phase 6. Planned layout:

- **Cloud Run service** `back-office-api`: built from `services/api/Dockerfile`.
- **Cloud Run jobs** `upload`, `reset`, `full-scan`, `resync`: same image, command
  `python -m app.jobs <kind> <job_id>`.
- **Secret Manager**: QuickBooks client ID/secret, rotating refresh token,
  `INTERNAL_SECRET`, `DATABASE_URL`, Gemini key.
- **Vercel**: `apps/web`, root directory set to `apps/web`.
- **Budget alert**: $5 on the Google Cloud billing account.
