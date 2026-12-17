"""Keep existing desktop shortcuts working after the scripts moved."""

from pathlib import Path
import runpy


if __name__ == "__main__":
    launcher = Path(__file__).resolve().parent / "script" / "launch.py"
    runpy.run_path(str(launcher), run_name="__main__")
