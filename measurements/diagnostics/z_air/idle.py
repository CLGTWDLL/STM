"""Read-only 97 Hz H2 idle control for the physically cleared bench run."""
from pathlib import Path
import sys
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent/'atomic_check'))
import observe
if __name__=='__main__':
    observe.HERE=BASE
    observe.capture(97,6)
