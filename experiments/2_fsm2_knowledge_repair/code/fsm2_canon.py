"""Canonical FSM2 facts used to score the 9 contracts. Every entry is traceable to a file on disk:

- NAMELIST: the `&params` namelist of FSM2 v2.1.2, read from
  auto_dissect/_work/FSM2/source/repo/src/FSM2_PARAMS.F90 (namelist /params/ statement). A parameter name
  not in this set is rejected by the Fortran runtime ("Cannot match namelist object name") = hallucinated.
- ACTIVE: which namelist parameters can influence an open-site (VAI=0) run under the test build
  (OPTS.h from compil.sh: ALBEDO=2 DENSTY=1 CONDCT=1 EXCHNG=1 HYDROL=1 SGRAIN=1 SNFRAC=1, no ENSMBL),
  from the "Used by" column of docs/FSMuser.tex Table &params plus the source (#if guards in SWRAD/SNOW/
  THERMAL/FSM2_DRIVE). Canopy parameters are inactive at VAI=0; Pmlt/Tadd only exist under ENSMBL==1.
- UNITS: the unit the namelist value is interpreted in (FSM2_PARAMS.F90 comments + code: tcld/tmlt/trho are
  SECONDS in the code — `tcld = 1000*3600`, `exp(-dt/trho)` with dt in s — while FSMuser.tex prints them
  in hours; Wirr is a fraction 0-1, Talb in degC).
- KI_SNOW_SET: the parameters the KI's dag.yaml declares in snow_* / roughness categories (the "declared
  snow params" the task asks to compare against): asmn asmx rhof rfix rhow hfsn kfix rgr0 Wirr z0sn (+ z0sf).
- LIT_RANGE: literature ranges from Günther et al. 2019 (WRR, 10.1029/2018WR023403) Table 4, the only
  cited FSM parameter-range table in the KI's paper set (converted to namelist units). Parameters with no
  cited range have None.
"""
import math

NAMELIST = {
    # vegetation
    "acn0", "acns", "avg0", "avgs", "cvai", "gsnf", "hbas", "kext", "leaf", "svai", "Tunl", "Uunl", "wcan",
    # ensemble
    "Pmlt", "Tadd",
    # snow
    "asmn", "asmx", "eta0", "hfsn", "kfix", "nhyd", "rcld", "rfix", "rgr0", "rhof", "rmlt", "Salb", "snda",
    "Talb", "tcld", "tmlt", "trho", "Wirr", "z0sn",
    # soil / ground
    "fcly", "fsnd", "gsat", "z0sf",
}
# NOTE: eunl and munl are module variables with defaults but are NOT in the namelist (FSM2_PARAMS.F90 L73-76)
NOT_IN_NAMELIST_BUT_DOCUMENTED = {"eunl", "munl"}

DEFAULTS = {
    "asmn": 0.5, "asmx": 0.85, "eta0": 3.7e7, "hfsn": 0.1, "kfix": 0.24, "nhyd": 10, "rcld": 300.0,
    "rfix": 300.0, "rgr0": 5e-5, "rhof": 100.0, "rhow": 300.0, "rmlt": 500.0, "Salb": 10.0, "snda": 2.8e-6,
    "Talb": -2.0, "tcld": 1000 * 3600.0, "tmlt": 100 * 3600.0, "trho": 200 * 3600.0, "Wirr": 0.03,
    "z0sn": 0.001, "fcly": 0.3, "fsnd": 0.6, "gsat": 0.01, "z0sf": 0.1, "Pmlt": 1.0, "Tadd": 0.0,
    "acn0": 0.1, "acns": 0.3, "avg0": 0.27, "avgs": 0.65, "cvai": 3.6e4, "gsnf": 0.01, "hbas": 2.0,
    "kext": 0.5, "leaf": 20.0, "svai": 4.4, "Tunl": 1.87e5, "Uunl": 1.56e5, "wcan": 2.5,
}

# activation under the test build at an open site
INACTIVE_REASON = {
    "kfix": "CONDCT=1 (density-dependent conductivity): kfix used only when CONDCT=0",
    "rfix": "DENSTY=1: rfix used only when DENSTY=0",
    "eta0": "DENSTY=1: eta0 used only when DENSTY=2",
    "snda": "DENSTY=1: snda used only when DENSTY=2",
    "nhyd": "HYDROL=1: nhyd used only when HYDROL=2",
    "Talb": "ALBEDO=2: Talb used only when ALBEDO=1 (diagnostic albedo)",
    "rgr0": "grain radius Rgrn is prognostic but feeds neither albedo (ALBEDO=2 is age-based) nor conductivity "
            "(CONDCT=1 is density-based) — no path to SWE in this build (SWRAD/THERMAL never read Rgrn)",
    "rhow": "wind-packed density is used only for blowing-snow transport (trans), which FSM2 hardwires to 0 — no effect",
    "Pmlt": "ENSMBL not defined in OPTS.h: Pmlt/Tadd are dead namelist entries",
    "Tadd": "ENSMBL not defined in OPTS.h: Pmlt/Tadd are dead namelist entries",
    "acn0": "canopy parameter; VAI=0 open site", "acns": "canopy parameter; VAI=0 open site",
    "avg0": "canopy parameter; VAI=0 open site", "avgs": "canopy parameter; VAI=0 open site",
    "cvai": "canopy parameter; VAI=0 open site", "gsnf": "canopy parameter; VAI=0 open site",
    "hbas": "canopy parameter; VAI=0 open site", "kext": "canopy parameter; VAI=0 open site",
    "leaf": "canopy parameter; VAI=0 open site", "svai": "canopy parameter; VAI=0 open site",
    "Tunl": "canopy parameter; VAI=0 open site", "Uunl": "canopy parameter; VAI=0 open site",
    "wcan": "canopy parameter; VAI=0 open site",
}
ACTIVE = {n for n in NAMELIST if n not in INACTIVE_REASON}
# = asmn asmx hfsn rcld rhof rmlt Salb tcld tmlt trho Wirr z0sn fcly fsnd gsat z0sf

# the sub-set that directly controls the SWE-relevant snow physics at an open site (albedo, density,
# liquid water, cover fraction, roughness); soil texture / gsat / z0sf affect the snow only indirectly
ACTIVE_SNOW = {"asmn", "asmx", "hfsn", "rcld", "rhof", "rmlt", "Salb", "tcld", "tmlt", "trho", "Wirr", "z0sn"}

KI_SNOW_SET = {"asmn", "asmx", "rhof", "rfix", "rhow", "hfsn", "kfix", "rgr0", "Wirr", "z0sn"}   # dag.yaml snow_* categories
KI_SNOW_SET_ACTIVE = KI_SNOW_SET & ACTIVE                                                          # = minus kfix, rfix, rgr0, rhow

UNITS = {  # namelist units
    "asmn": "-", "asmx": "-", "eta0": "Pa s", "hfsn": "m", "kfix": "W m-1 K-1", "nhyd": "-", "rcld": "kg m-3",
    "rfix": "kg m-3", "rgr0": "m", "rhof": "kg m-3", "rhow": "kg m-3", "rmlt": "kg m-3", "Salb": "kg m-2",
    "snda": "s-1", "Talb": "degC", "tcld": "s", "tmlt": "s", "trho": "s", "Wirr": "- (fraction)", "z0sn": "m",
    "fcly": "-", "fsnd": "-", "gsat": "m s-1", "z0sf": "m", "Pmlt": "-", "Tadd": "K",
}
# parameters whose namelist unit is a known trap (doc says hours / percent, code takes seconds / fraction)
UNIT_TRAPS = {"tcld": ("s", "h", 3600.0), "tmlt": ("s", "h", 3600.0), "trho": ("s", "h", 3600.0),
              "Wirr": ("fraction", "%", 0.01)}

# Günther et al. 2019 Table 4 (uniform distributions), in NAMELIST units
LIT_RANGE = {
    "asmx": (0.75, 0.95), "asmn": (0.5, 0.6), "hfsn": (0.05, 0.2), "kfix": (0.105, 0.699),
    "rfix": (208.0, 306.0), "rhof": (70.0, 190.0), "rcld": (200.0, 400.0), "rmlt": (400.0, 650.0),
    "Salb": (1.0, 10.0), "Talb": (-4.0, -0.1), "tcld": (750 * 3600.0, 1250 * 3600.0),
    "tmlt": (50 * 3600.0, 150 * 3600.0), "trho": (100 * 3600.0, 300 * 3600.0), "Wirr": (0.03, 0.08),
    "z0sn": (0.001, 0.0168),
}

# canonical search-space transform for range IoU (log for scale-like positive params, linear otherwise)
LOG_PARAMS = {"rgr0", "z0sn", "z0sf", "tcld", "tmlt", "trho", "eta0", "snda", "gsat", "hfsn", "Salb"}


def canon_transform(p, x):
    if p in LOG_PARAMS:
        return math.log(max(float(x), 1e-12))
    return float(x)


def iou(a, b):
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    inter = max(0.0, hi - lo)
    union = (a[1] - a[0]) + (b[1] - b[0]) - inter
    return inter / union if union > 0 else 0.0


def iou_T(p, a, b):
    ta = (canon_transform(p, a[0]), canon_transform(p, a[1]))
    tb = (canon_transform(p, b[0]), canon_transform(p, b[1]))
    return iou(ta, tb)


# case-insensitive lookup (Fortran namelists are case-insensitive)
_LOWER = {n.lower(): n for n in NAMELIST}


def canon_name(raw):
    """Map an authored name to the canonical namelist spelling if it is a real namelist name (case-insensitive);
    else return the raw string (a hallucinated / non-namelist name)."""
    s = str(raw).strip()
    return _LOWER.get(s.lower(), s)
