from switcher.core.events import Act, Click, Key
from switcher.linux.codes import UNIDENTIFIED
from switcher.linux.wire import decode, encode_click, encode_key


def clock():
    return 12.5


def test_encode():
    assert encode_key(34, 1) == b"K 34 1\n"
    assert encode_click() == b"C\n"


def test_decode_key_with_daemon_time():
    assert decode(b"K 34 1\n", clock=clock) == Key("KeyG", Act.DOWN, 12.5)
    assert decode(b"K 34 0\n", clock=clock) == Key("KeyG", Act.UP, 12.5)
    assert decode(b"K 34 2\n", clock=clock) == Key("KeyG", Act.REPEAT, 12.5)


def test_decode_default_clock_is_monotonic():
    ev = decode(b"K 34 1\n")
    assert isinstance(ev, Key) and ev.code == "KeyG"


def test_decode_click():
    assert decode(b"C\n", clock=clock) == Click(12.5)


def test_roundtrip():
    assert decode(encode_key(42, 0), clock=clock) == Key("ShiftLeft", Act.UP, 12.5)
    assert decode(encode_click(), clock=clock) == Click(12.5)


def test_unmapped_code_decodes_to_unidentified():
    assert decode(b"K 59 1\n", clock=clock) == Key(UNIDENTIFIED, Act.DOWN, 12.5)


def test_garbage_is_none():
    for line in (
        b"", b"\n", b"garbage\n", b"K\n", b"K 34\n", b"K 34 3\n", b"K 34 -1\n",
        b"K -5 1\n", b"K x 1\n", b"K 34 1 9\n", b"C 1\n", b"\xff\xfe\n", b"k 34 1\n",
        b"K \xd9\xa3 1\n",  # не-ASCII цифра
    ):
        assert decode(line, clock=clock) is None, line
