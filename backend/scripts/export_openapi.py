"""Write the generated OpenAPI document to backend/openapi.json.

    cd backend && python -m scripts.export_openapi
"""

import json
import os
from pathlib import Path

os.environ.setdefault("APP_ENV", "development")
from app.main import app  # noqa: E402

out = Path(__file__).resolve().parents[1] / "openapi.json"
out.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
print(f"wrote {out} ({len(app.openapi()['paths'])} paths)")
