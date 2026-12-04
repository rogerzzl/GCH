"""Build Figure 4 (numerical search after formulation) from source_data/.

Usage: python make_figure_4.py   ->  output/Figure_4.{pdf,svg,png}
"""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'shared'))
from assemble import assemble

for script in ['panel_a_vic_paired.py', 'panel_b_gr4j.py']:
    subprocess.run([sys.executable, str(HERE / script)], check=True, cwd=HERE)
for path in assemble(HERE, HERE / 'output' / 'Figure_4'):
    print(path)
