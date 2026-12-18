import pytest

from semhunt.operator import parse_view, parse_views, practice_id


def test_parse_view_keys_and_flags():
    v = parse_view("10,-5.5,6000,f,c,dz=-20,spot=3,tilt=30,det=bse,hv=5000,stigx=0.01")
    assert v["x"] == pytest.approx(10e-6) and v["y"] == pytest.approx(-5.5e-6) and v["mag"] == 6000
    assert v["flags"] == "fc" and v["dz_um"] == -20
    assert v["set"] == {"spot": 3.0, "tilt": 30.0, "detector": "bse", "hv": 5000.0, "stigX": 0.01}


def test_parse_views_multi_and_errors():
    assert len(parse_views("0,0,100; 1,2,500,f ;")) == 2
    with pytest.raises(ValueError):
        parse_view("0,0")
    with pytest.raises(ValueError):
        parse_view("0,0,100,focus=3")
    with pytest.raises(ValueError):
        parse_view("0,0,100,x")


def test_practice_id_refuses_scored():
    assert practice_id("particle-find") == "try-hunt-particle-find"
    assert practice_id("try-hunt-gap-particle") == "try-hunt-gap-particle"
    for bad in ("hunt-particle-find", "hunt-cone-angle"):
        with pytest.raises(SystemExit):
            practice_id(bad)
