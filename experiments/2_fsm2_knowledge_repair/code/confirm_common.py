"""Constants of the prescribed FSM2 repairs and objective checks.

Reduced copy of the study harness configuration: only the values read by repair_rules.py are kept.
"""
TARGET_SYNONYMS = {"SWE", "swe", "snow_water_equivalent"}    # authored target names mapped to the runner output
TARGET_CANON = "snw"
# hours -> seconds only for these namelist parameters, and only when the authored default lies in the
# documented hours range (FSM2 documentation: tcld = 1000 h, tmlt = 100 h, trho = 200 h)
HOURS_PARAMS = {"tcld": (100.0, 10000.0), "tmlt": (10.0, 1000.0), "trho": (20.0, 2000.0)}
HOURS_TO_SECONDS = 3600.0
BOX_CAP_FACTOR = 100.0
UNITLESS_MAX_HOURS_VALUE = 5.0 * 3600.0
# Wirr percent -> fraction only when the authored default lies in the documented percent range
WIRR_PERCENT_RANGE = (1.0, 20.0)
WIRR_PERCENT_TO_FRACTION = 0.01
REPAIR_FIELDS = ("default", "range", "hard_bounds")           # the only keys a unit repair may touch
OBJECTIVE_WHITELIST = {"nse": "nse", "kge": "kge", "r": "r"}
OBJECTIVE_DIRECTION_REQUIRED = "maximize"
