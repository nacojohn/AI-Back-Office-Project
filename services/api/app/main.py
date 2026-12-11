from fastapi import FastAPI

from app.routers import (
    accuracy,
    assistant,
    flags,
    health,
    labels,
    qbo,
    reset,
    scan,
    sop,
    sync,
    transactions,
    uploads,
)

app = FastAPI(title="AI Back Office API", version="0.1.0")

# Public: liveness only. Every other router is added with
# dependencies=[Depends(require_internal_secret)], except QuickBooks webhooks,
# which verify Intuit's signature instead.
app.include_router(health.router)
app.include_router(uploads.router)
app.include_router(qbo.router)
app.include_router(labels.router)
app.include_router(reset.router)
app.include_router(sync.router)
app.include_router(transactions.router)
app.include_router(scan.router)
app.include_router(flags.router)
app.include_router(accuracy.router)
app.include_router(sop.router)
app.include_router(assistant.router)
