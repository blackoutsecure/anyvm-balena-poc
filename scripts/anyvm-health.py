#!/usr/bin/env python3
"""Report VM health for stock images, or HTTP application readiness for custom ones."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys


runtime_path = Path("/opt/balena-anyvm/runtime.py")
spec = importlib.util.spec_from_file_location("anyvm_runtime", runtime_path)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)

try:
    config = runtime.config(os.environ)
    healthy, detail = runtime.health(config)
except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
    print(f"ERROR: {error}", file=sys.stderr)
    raise SystemExit(1)

if not healthy:
    print(f"ERROR: {detail}", file=sys.stderr)
    raise SystemExit(1)
print(detail)
