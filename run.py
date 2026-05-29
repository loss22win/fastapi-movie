import sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

import uvicorn
from main import app

uvicorn.run(app, host="127.0.0.1", port=8000)
