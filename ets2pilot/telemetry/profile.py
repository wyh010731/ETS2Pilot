"""Read saved ETS2 transmission preferences."""
import re
from pathlib import Path

def simple_automatic_configured():
    documents=Path.home()/'Documents'/'Euro Truck Simulator 2'
    modes=set()
    for folder in ('profiles','steam_profiles'):
        for config in (documents/folder).glob('*/config_local.cfg'):
            try:
                match=re.search(r'^\s*uset g_trans "(\d+)"',config.read_text(encoding='utf-8',errors='replace'),re.M)
            except OSError:
                continue
            if match:
                modes.add(match.group(1))
    return modes=={'0'}
