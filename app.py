"""Portable entry point used by ThunderBird.exe and Windows autostart."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
if __name__ == '__main__':
    from app import main
    main()
