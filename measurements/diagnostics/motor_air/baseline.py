"""Idle monitoring only. No motor or actuator commands."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'atomic_check'))
import observe
if __name__=='__main__':
    observe.HERE=ROOT
    observe.capture(97,5)
