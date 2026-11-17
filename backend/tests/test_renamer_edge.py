import pytest

from megabot.renamer import plan


# prefix

def test_prefix_simple():
    assert plan("prefix", "NEW_", ["a.txt", "b.mp4"]) == ["NEW_a.txt", "NEW_b.mp4"]


def test_prefix_empty_prefix_keeps_names():
    assert plan("prefix", "", ["a.txt"]) == ["a.txt"]


# suffix - must preserve extension

def test_suffix_keeps_extension():
    assert plan("suffix", "_v2", ["a.txt", "b.mp4"]) == ["a_v2.txt", "b_v2.mp4"]


def test_suffix_no_extension():
    assert plan("suffix", "_x", ["README"]) == ["README_x"]


def test_suffix_dotfile_treated_as_name():
    # os.path.splitext(".bashrc") -> (".bashrc", "") so stem is ".bashrc"
    assert plan("suffix", "_x", [".bashrc"]) == [".bashrc_x"]


# replace / remove with | and quotes

def test_replace_simple():
    assert plan("replace", "foo | bar", ["foofile.txt", "nofoo.mp4"]) == ["barfile.txt", "nobar.mp4"]


def test_replace_quoted_preserves_spaces():
    # quoted parts should preserve surrounding spaces
    assert plan("replace", "' a ' | '_b_'", ["x a y.txt"]) == ["x_b_y.txt"]


def test_replace_empty_find_raises():
    with pytest.raises(ValueError):
        plan("replace", " | new", ["x.txt"])


def test_replace_missing_pipe_raises():
    with pytest.raises(ValueError):
        plan("replace", "foo bar", ["x.txt"])


def test_remove_simple():
    assert plan("remove", "spam", ["spamfile.txt", "ham.mp4"]) == ["file.txt", "ham.mp4"]


def test_remove_empty_raises():
    with pytest.raises(ValueError):
        plan("remove", "", ["x.txt"])


# regex (with groups and bad regex)

def test_regex_groups():
    out = plan("regex", r"(\d+) | ep\1", ["s01e05.mkv"])
    assert out == ["sep01eep05.mkv"]


def test_regex_backreference_rename():
    out = plan("regex", r"^(.+?)\.(.+)$ | \2.\1", ["name.ext"])
    assert out == ["ext.name"]


def test_regex_bad_pattern_raises():
    with pytest.raises(ValueError):
        plan("regex", "([unclosed | x", ["a.txt"])


# case modes

def test_case_upper_keeps_ext():
    assert plan("case", "upper", ["hello world.TXT"]) == ["HELLO WORLD.TXT"]


def test_case_lower():
    assert plan("case", "lower", ["Hello.TXT"]) == ["hello.TXT"]


def test_case_title():
    assert plan("case", "title", ["hello world.txt"]) == ["Hello World.txt"]


def test_case_sentence():
    assert plan("case", "sentence", ["hELLO wORLD.txt"]) == ["Hello world.txt"]


def test_case_invalid_mode_raises():
    with pytest.raises(ValueError):
        plan("case", "camel", ["a.txt"])


# numbering - start, pad, natural sort, {name}

def test_number_default_start_pad():
    # default start=1, pad computed from count (min 2)
    out = plan("number", "Ep {n}", ["b.mp4", "a.mp4"])
    # natural sort: a before b → a gets 01, b gets 02 (pad min 2)
    assert out == ["Ep 02.mp4", "Ep 01.mp4"]


def test_number_custom_start_and_pad():
    out = plan("number", "Ep {n} 5 4", ["x.mp4", "y.mp4"])
    # start=5, pad=4; natural sort x,y -> x=0005, y=0006
    assert out == ["Ep 0005.mp4", "Ep 0006.mp4"]


def test_number_start_only():
    out = plan("number", "S01E{n} 10", ["a.mkv", "b.mkv", "c.mkv"])
    # start=10, pad auto = max(2,len("12"))=2
    assert out == ["S01E10.mkv", "S01E11.mkv", "S01E12.mkv"]


def test_number_natural_sort():
    # natural sort: 2 before 10
    out = plan("number", "f{n}", ["x10.mp4", "x2.mp4", "x1.mp4"])
    # order by natural: x1, x2, x10 → 01,02,03
    # x1->01, x2->02, x10->03, mapped back to original positions
    assert out == ["f03.mp4", "f02.mp4", "f01.mp4"]


def test_number_with_name_token():
    out = plan("number", "{n}-{name} 1 2", ["b.txt", "a.txt"])
    # natural sort a,b → a=01, b=02
    assert out == ["02-b.txt", "01-a.txt"]


def test_number_missing_placeholder_raises():
    with pytest.raises(ValueError):
        plan("number", "NoToken", ["a.txt"])


# unknown mode
def test_unknown_mode_raises():
    with pytest.raises(ValueError):
        plan("shuffle", "x", ["a.txt"])
