from pathlib import Path
import runpy


if __name__ == '__main__':
    workspace = Path(__file__).resolve().parents[3]
    decoder = workspace / '01_lower_firmware_ps_pl/01_active_mobile_positioning/tools/exp_capture.py'
    runpy.run_path(str(decoder), run_name='__main__')
