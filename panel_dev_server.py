"""Lightweight panel API server (no T5/Messenger stack). Used when app.py model load fails."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from panel_api.config import get_settings
from panel_api.db import get_session_factory, init_db
from panel_api.router import api_router
from panel_api.services.bootstrap import run_bootstrap

init_db()
_db = get_session_factory()()
try:
    summary = run_bootstrap(_db)
    print(f"Panel bootstrap: {summary}")
finally:
    _db.close()

app = FastAPI(title="Woccon Panel API")
_ps = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ps.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)


@app.get("/health")
def health():
    return {"status": "healthy", "panel_only": True}


if __name__ == "__main__":
    port = int(__import__("os").environ.get("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
