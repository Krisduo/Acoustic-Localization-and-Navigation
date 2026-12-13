from pathlib import Path
import sys

WORKSPACE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(WORKSPACE / '03_algo_python' / '04_gen4_v1_hierarchical_mst'))

from v1_hierarchical.event_csv import main

if __name__ == '__main__':
    raise SystemExit(main())
