import os,sys
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
root = Path(__file__).resolve().parent
sys.path[:0] = [str(root.parent/'src'),str(root)]
