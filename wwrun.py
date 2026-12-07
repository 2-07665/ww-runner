"""Entry point for AUTO-MAS: ``python.exe wwrun.py run daily``.

Works from any working directory, without installing the package.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ww_runner.cli import main  # noqa: E402

raise SystemExit(main())
