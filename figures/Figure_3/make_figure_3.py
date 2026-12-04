"""Build Figure 3 (FSM2 formulation errors and prescribed repairs) from source_data/.

Usage: python make_figure_3.py   ->  output/Figure_3.{pdf,svg,png}
"""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'shared'))
from assemble import assemble

for script in ['panel_a_firstpass.py', 'panel_b_timescale.py', 'panel_c_holdout.py']:
    subprocess.run([sys.executable, str(HERE / script)], check=True, cwd=HERE)
for path in assemble(HERE, HERE / 'output' / 'Figure_3'):
    print(path)
