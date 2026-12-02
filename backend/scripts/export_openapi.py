"""Write openapi.json for frontend type generation (Phase 3: openapi-typescript).

    cd backend && python -m scripts.export_openapi ../frontend/openapi.json
"""
import json
import sys

from app.config import Settings
from app.main import create_app

app = create_app(Settings())
out = sys.argv[1] if len(sys.argv) > 1 else "openapi.json"
with open(out, "w") as f:
    json.dump(app.openapi(), f, indent=1)
print("wrote", out)
