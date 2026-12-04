"""Source data for Figure 4: 3,000 VIC search records, 20 VIC endpoints and 21 GR4J endpoints."""
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent


def load(name):
    return pd.read_csv(ROOT / 'source_data' / name)
