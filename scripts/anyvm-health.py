#!/usr/bin/env python3
"""Report health only when the configured guest readiness contract passes."""
import importlib.util
import os
from pathlib import Path
import sys


runtime_path = Path("/opt/balena-anyvm/runtime.py")
spec = importlib.util.spec_from_file_location("anyvm_runtime", runtime_path)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)

try:
    config = runtime.config(os.environ)
    healthy, detail = runtime.guest_readiness(config)
except (OSError, ValueError, PermissionError) as error:
    print(f"ERROR: {error}", file=sys.stderr)
    raise SystemExit(1)

if not healthy:
    print(f"ERROR: {detail}", file=sys.stderr)
    raise SystemExit(1)
print("AnyVM guest is ready")
