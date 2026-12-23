"""Copy the owner's previous video (kept outside the repository) to previous/. Usage: gen.py <folder>"""

import shutil
import sys
from pathlib import Path

shutil.copytree(Path.home() / ".cache/skillbench/vid/previous", Path(sys.argv[1]) / "previous")
