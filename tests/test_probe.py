from semhunt.probe import BUILTIN, Setting, conclusive, parse_setting, parse_settings


def test_parse_setting_grammar():
    assert parse_setting("40") == Setting(40.0)
    assert parse_setting("-100@4400/1~0.02:-0.01") == Setting(-100.0, 4400.0, 1.0, (0.02, -0.01))
    assert [s.dz_um for s in parse_settings("0@8000/1,100@8000/1,0")] == [0.0, 100.0, 0.0]


def test_conclusive():
    assert not conclusive([{"reason": "not at the target"}] * 3)
    assert conclusive([{"reason": "not at the target"}, {"reason": "target not sharp"}])
    assert conclusive([{"reason": "correct", "correct": True}])


def test_builtin_is_practice_only():
    from semhunt.operator import practice_id
    for ex in BUILTIN:
        assert practice_id(ex.task).startswith("try-hunt-")
        if ex.kind == "submit":
            parse_settings(ex.settings)
