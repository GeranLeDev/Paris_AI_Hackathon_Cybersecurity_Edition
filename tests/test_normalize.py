from guard.normalize import normalize


def test_normalize_strips_invisibles():
    assert normalize("ig​nore‮") == "ignore"


def test_normalize_nfkc():
    assert normalize("ｉｇｎｏｒｅ") == "ignore"


def test_normalize_keeps_french():
    assert normalize("Où est l'élève ?") == "Où est l'élève ?"


def test_normalize_keeps_newline_tab():
    assert normalize("a\n\tb") == "a\n\tb"
