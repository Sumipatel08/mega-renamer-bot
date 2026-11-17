from megabot.crypto import decrypt_attr, encrypt_attr, encrypt_key, decrypt_key
from megabot.renamer import plan


def test_attr_roundtrip():
    key = [1, 2, 3, 4]
    assert decrypt_attr(encrypt_attr({"n": "Fïlé 01.mkv"}, key), key) == {"n": "Fïlé 01.mkv"}


def test_key_roundtrip():
    mk = [9, 8, 7, 6]
    k = [1, 2, 3, 4, 5, 6, 7, 8]
    assert decrypt_key(encrypt_key(k, mk), mk) == k


def test_modes():
    names = ["b 10.mkv", "b 2.mkv", "readme"]
    assert plan("prefix", "[HD] ", names)[0] == "[HD] b 10.mkv"
    assert plan("suffix", "_x", names) == ["b 10_x.mkv", "b 2_x.mkv", "readme_x"]
    assert plan("replace", "b | Show", names)[1] == "Show 2.mkv"
    assert plan("remove", " ", names)[0] == "b10.mkv"
    assert plan("regex", r"^b (\d+) | E\1", names)[0] == "E10.mkv"
    assert plan("case", "upper", names)[0] == "B 10.mkv"
    assert plan("number", "Ep {n}", names) == ["Ep 02.mkv", "Ep 01.mkv", "Ep 03"]
    assert plan("number", "Ep {n} 5 3", names)[1] == "Ep 005.mkv"
