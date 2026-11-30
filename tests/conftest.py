import os
import sys
from pathlib import Path

# main.py reads required keys at import time; tests never touch the network.
for _k in ("BRAVE_API_KEY", "OPENROUTER_API_KEY"):
    os.environ.setdefault(_k, "test-placeholder")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
