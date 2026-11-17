from megabot.bot import new_name
from megabot.crypto import decrypt_attr, encrypt_attr, encrypt_key, decrypt_key

P = "@FreeDish1 [TG]"


def test_attr_roundtrip():
    key = [1, 2, 3, 4]
    assert decrypt_attr(encrypt_attr({"n": "Fïlé 01.mkv"}, key), key) == {"n": "Fïlé 01.mkv"}


def test_key_roundtrip():
    mk = [9, 8, 7, 6]
    k = [1, 2, 3, 4, 5, 6, 7, 8]
    assert decrypt_key(encrypt_key(k, mk), mk) == k


def test_prefix():
    assert new_name("Movie.mkv", P, False) == "@FreeDish1 [TG] Movie.mkv"
    assert new_name("@FreeDish1 [TG] Movie.mkv", P, False) is None
    assert new_name("@Other [HD] Movie.mkv", P, False) == "@FreeDish1 [TG] @Other [HD] Movie.mkv"


def test_swap():
    assert new_name("@Other [HD] Movie.mkv", P, True) == "@FreeDish1 [TG] Movie.mkv"
    assert new_name("@Other_ch - Movie.mkv", P, True) == "@FreeDish1 [TG] Movie.mkv"
    assert new_name("Movie.mkv", P, True) == "@FreeDish1 [TG] Movie.mkv"
