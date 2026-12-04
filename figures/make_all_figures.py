"""Rebuild Figures 2-4 from their source data (run from any directory)."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
for folder, script in [('Figure_2', 'make_figure_2.py'), ('Figure_3', 'make_figure_3.py'),
                       ('Figure_4', 'make_figure_4.py')]:
    print('==', folder)
    subprocess.run([sys.executable, str(HERE / folder / script)], check=True, cwd=HERE / folder)
