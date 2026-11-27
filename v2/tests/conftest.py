"""Keep the V2 imports and the shared maintenance tools available to pytest."""
from pathlib import Path
import sys


source = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(source))
sys.path.append(str(source.parent))
