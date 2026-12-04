"""Data and style access for the Figure 3 panels."""
from pathlib import Path
import sys
import json
import pandas as pd
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'shared'))
from style import *

def inputs():
    return (pd.read_csv(HERE/'source_data/proposals.csv'),
            pd.read_csv(HERE/'source_data/endpoints.csv'),
            pd.read_csv(HERE/'source_data/authors.csv'))

def appearance(condition,tier):
    return (TEAL if tier=='r4units' else CONDITION[condition],
            '--' if tier=='r4target' else '-',
            {'first_pass':'o','r4target':'^','r4units':'D'}[tier])
