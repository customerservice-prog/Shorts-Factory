"""Keep converter storage and settings separate from studio projects."""
import hashlib
import os
from pathlib import Path


def getenv(name, default=None):
    base = Path(os.getenv("DATA_DIR", "./data")).resolve() / "clipconvert"
    # These paths are intentionally not inherited from the former standalone
    # service. The studio only recognizes its own 20-character job directories.
    if name == "MEDIA_DIR":
        return str(base / "media")
    if name == "STATE_DB":
        return str(base / "state.sqlite3")
    explicit = os.getenv("CLIPCONVERT_" + name)
    if explicit is not None:
        return explicit
    if name == "SITE_URL":
        domain = os.getenv("RAILWAY_PUBLIC_DOMAIN")
        return ("https://" + domain if domain else "http://localhost:8080") + "/clipconvert"
    if name == "SESSION_SECRET" and os.getenv("APP_PASSWORD"):
        return hashlib.sha256(("clipconvert-session:" + os.environ["APP_PASSWORD"]).encode()).hexdigest()
    if name == "MAX_ACTIVE_JOBS":
        return "1"
    return default
