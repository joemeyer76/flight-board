from flightboard import markets


def _data(short, long_):
    meta = {"regularMarketPrice": 100.0, "chartPreviousClose": 99.0, "currency": "USD",
            "shortName": short, "longName": long_}
    return {"chart": {"result": [{"meta": meta, "indicators": {"quote": [{"close": [99, 100]}]}}]}}


def test_full_name_beats_yahoos_cut_short_name():
    q = markets.parse("VTI", _data("Vanguard Morningstar Total Stoc",
                                   "Vanguard Morningstar Total Stock Market ETF"))
    assert q.name == "Vanguard Morningstar Total Stock Market ETF"


def test_very_long_full_name_falls_back_to_short():
    q = markets.parse("XYZ", _data("Example Fund", "Example Very Long Index Fund ETF Shares Class Z Units"))
    assert q.name == "Example Fund"


def test_missing_names_fall_back_to_symbol():
    q = markets.parse("ABC", _data(None, None))
    assert q.name == "ABC"
