"""Acquire a short idle baseline, no electrode commands. H2 v1.9, COM4 project device only."""
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'atomic_check'))
import observe
if __name__=='__main__':
    observe.HERE=HERE
    observe.capture(97,15)
