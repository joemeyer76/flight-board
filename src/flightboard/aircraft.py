"""Aircraft type codes → friendly names and a silhouette shape.

Covers the types most likely over a Florida backyard; anything else falls back to
adsbdb's manufacturer/model and the ADS-B emitter category for the shape.
"""

from __future__ import annotations

# Silhouette kinds (drawn in silhouette.py)
NARROW, WIDE, REGIONAL, BIZJET, TURBOPROP, PISTON_HIGH, PISTON_LOW, HELI = (
    "narrow", "wide", "regional", "bizjet", "turboprop", "piston_high", "piston_low", "heli")

TYPES: dict[str, tuple[str, str]] = {
    # Boeing
    "B712": ("Boeing 717", REGIONAL),
    "B737": ("Boeing 737-700", NARROW), "B738": ("Boeing 737-800", NARROW),
    "B739": ("Boeing 737-900", NARROW), "B37M": ("Boeing 737 MAX 7", NARROW),
    "B38M": ("Boeing 737 MAX 8", NARROW), "B39M": ("Boeing 737 MAX 9", NARROW),
    "B752": ("Boeing 757-200", NARROW), "B753": ("Boeing 757-300", NARROW),
    "B762": ("Boeing 767-200", WIDE), "B763": ("Boeing 767-300", WIDE),
    "B764": ("Boeing 767-400", WIDE),
    "B772": ("Boeing 777-200", WIDE), "B77L": ("Boeing 777-200LR", WIDE),
    "B77W": ("Boeing 777-300ER", WIDE), "B788": ("Boeing 787-8", WIDE),
    "B789": ("Boeing 787-9", WIDE), "B78X": ("Boeing 787-10", WIDE),
    "B744": ("Boeing 747-400", WIDE), "B748": ("Boeing 747-8", WIDE),
    # Airbus
    "BCS1": ("Airbus A220-100", NARROW), "BCS3": ("Airbus A220-300", NARROW),
    "A319": ("Airbus A319", NARROW), "A320": ("Airbus A320", NARROW),
    "A321": ("Airbus A321", NARROW), "A19N": ("Airbus A319neo", NARROW),
    "A20N": ("Airbus A320neo", NARROW), "A21N": ("Airbus A321neo", NARROW),
    "A332": ("Airbus A330-200", WIDE), "A333": ("Airbus A330-300", WIDE),
    "A339": ("Airbus A330-900", WIDE), "A359": ("Airbus A350-900", WIDE),
    "A35K": ("Airbus A350-1000", WIDE), "A388": ("Airbus A380", WIDE),
    # Regional jets
    "CRJ2": ("Bombardier CRJ200", REGIONAL), "CRJ7": ("Bombardier CRJ700", REGIONAL),
    "CRJ9": ("Bombardier CRJ900", REGIONAL), "E170": ("Embraer 170", NARROW),
    "E75L": ("Embraer 175", NARROW), "E75S": ("Embraer 175", NARROW),
    "E190": ("Embraer 190", NARROW), "E195": ("Embraer 195", NARROW),
    "E290": ("Embraer E190-E2", NARROW), "E295": ("Embraer E195-E2", NARROW),
    # Turboprops
    "DH8D": ("De Havilland Dash 8-400", TURBOPROP), "AT72": ("ATR 72", TURBOPROP),
    "AT76": ("ATR 72-600", TURBOPROP), "BE20": ("Beechcraft King Air 200", TURBOPROP),
    "BE9L": ("Beechcraft King Air 90", TURBOPROP), "B350": ("Beechcraft King Air 350", TURBOPROP),
    "C208": ("Cessna Caravan", TURBOPROP), "PC12": ("Pilatus PC-12", TURBOPROP),
    "TBM9": ("Daher TBM 900", TURBOPROP), "TBM7": ("Daher TBM 700", TURBOPROP),
    "C130": ("Lockheed C-130 Hercules", TURBOPROP),
    # Business jets
    "C25A": ("Cessna Citation CJ2", BIZJET), "C25B": ("Cessna Citation CJ3", BIZJET),
    "C25C": ("Cessna Citation CJ4", BIZJET), "C510": ("Cessna Citation Mustang", BIZJET),
    "C560": ("Cessna Citation V", BIZJET), "C56X": ("Cessna Citation Excel", BIZJET),
    "C680": ("Cessna Citation Sovereign", BIZJET), "C68A": ("Cessna Citation Latitude", BIZJET),
    "C700": ("Cessna Citation Longitude", BIZJET), "E50P": ("Embraer Phenom 100", BIZJET),
    "E55P": ("Embraer Phenom 300", BIZJET), "CL30": ("Bombardier Challenger 300", BIZJET),
    "CL35": ("Bombardier Challenger 350", BIZJET), "CL60": ("Bombardier Challenger 600", BIZJET),
    "GLF4": ("Gulfstream IV", BIZJET), "GLF5": ("Gulfstream V", BIZJET),
    "GLF6": ("Gulfstream G650", BIZJET), "GL5T": ("Bombardier Global 5000", BIZJET),
    "GLEX": ("Bombardier Global Express", BIZJET), "LJ35": ("Learjet 35", BIZJET),
    "LJ45": ("Learjet 45", BIZJET), "LJ60": ("Learjet 60", BIZJET),
    "LJ75": ("Learjet 75", BIZJET), "H25B": ("Hawker 800", BIZJET),
    "F2TH": ("Dassault Falcon 2000", BIZJET), "FA7X": ("Dassault Falcon 7X", BIZJET),
    "PC24": ("Pilatus PC-24", BIZJET), "HDJT": ("HondaJet", BIZJET),
    "SF50": ("Cirrus Vision Jet", BIZJET),
    # Piston, high wing
    "C150": ("Cessna 150", PISTON_HIGH), "C152": ("Cessna 152", PISTON_HIGH),
    "C172": ("Cessna 172 Skyhawk", PISTON_HIGH), "C182": ("Cessna 182 Skylane", PISTON_HIGH),
    "C206": ("Cessna 206", PISTON_HIGH), "C210": ("Cessna 210", PISTON_HIGH),
    "P210": ("Cessna P210", PISTON_HIGH), "CH7A": ("Champion Citabria", PISTON_HIGH),
    "PA18": ("Piper Super Cub", PISTON_HIGH), "J3": ("Piper Cub", PISTON_HIGH),
    # Piston, low wing
    "P28A": ("Piper Cherokee", PISTON_LOW), "P28B": ("Piper Cherokee", PISTON_LOW),
    "P28R": ("Piper Arrow", PISTON_LOW), "PA32": ("Piper Saratoga", PISTON_LOW),
    "PA34": ("Piper Seneca", PISTON_LOW), "PA44": ("Piper Seminole", PISTON_LOW),
    "PA46": ("Piper Malibu", PISTON_LOW), "SR20": ("Cirrus SR20", PISTON_LOW),
    "SR22": ("Cirrus SR22", PISTON_LOW), "S22T": ("Cirrus SR22T", PISTON_LOW),
    "BE35": ("Beechcraft Bonanza", PISTON_LOW), "BE36": ("Beechcraft Bonanza", PISTON_LOW),
    "BE58": ("Beechcraft Baron", PISTON_LOW), "DA40": ("Diamond DA40", PISTON_LOW),
    "DA42": ("Diamond DA42", PISTON_LOW), "DA20": ("Diamond DA20", PISTON_LOW),
    "M20P": ("Mooney M20", PISTON_LOW), "M20T": ("Mooney M20", PISTON_LOW),
    "RV7": ("Van's RV-7", PISTON_LOW), "RV8": ("Van's RV-8", PISTON_LOW),
    "AA5": ("Grumman Tiger", PISTON_LOW),
    # Helicopters
    "R22": ("Robinson R22", HELI), "R44": ("Robinson R44", HELI), "R66": ("Robinson R66", HELI),
    "EC35": ("Airbus H135", HELI), "EC45": ("Airbus H145", HELI), "AS50": ("Airbus H125", HELI),
    "B06": ("Bell 206", HELI), "B407": ("Bell 407", HELI), "B429": ("Bell 429", HELI),
    "S76": ("Sikorsky S-76", HELI), "A109": ("Leonardo AW109", HELI),
    "A139": ("Leonardo AW139", HELI), "H60": ("Sikorsky Black Hawk", HELI),
    "H500": ("MD 500", HELI), "EXPL": ("MD 902 Explorer", HELI), "EC30": ("Airbus H130", HELI),
    "AS65": ("Eurocopter AS365 Dauphin", HELI), "EC55": ("Airbus H155", HELI),
    "H160": ("Airbus H160", HELI), "EC20": ("Airbus H120", HELI), "AS55": ("Airbus AS355", HELI),
    "B505": ("Bell 505", HELI), "B412": ("Bell 412", HELI), "B427": ("Bell 427", HELI),
    "B06T": ("Bell 206L LongRanger", HELI), "A119": ("Leonardo AW119", HELI),
    "A169": ("Leonardo AW169", HELI), "S70": ("Sikorsky S-70", HELI),
}

# ADS-B emitter category → shape, when the type code is unknown.
CATEGORY_KIND = {"A1": PISTON_HIGH, "A2": BIZJET, "A3": NARROW, "A4": NARROW,
                 "A5": WIDE, "A6": BIZJET, "A7": HELI}


def describe(type_code: str | None, category: str | None = None,
             adsbdb: dict | None = None) -> tuple[str | None, str]:
    """(friendly name, silhouette kind) for an aircraft."""
    code = (type_code or "").upper()
    if code in TYPES:
        return TYPES[code]
    kind = CATEGORY_KIND.get((category or "").upper(), NARROW)
    name = None
    if adsbdb and adsbdb.get("manufacturer"):
        model = (adsbdb.get("type") or code).split()[0] if (adsbdb.get("type") or code) else ""
        name = f"{adsbdb['manufacturer']} {model}".strip()
    return name or (code or None), kind
