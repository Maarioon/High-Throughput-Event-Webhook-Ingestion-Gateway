import json

import pytest

from gateway.backpressure import Limiter, visibility_timeout
from gateway.processor import Permanent, Processor
from gateway.signature import sign, verify

S = b"secret"


def test_signature_accepts_valid_rejects_tamper_and_replay():
    body = b'{"id":"1"}'
    sig = sign(S, 1000, body)
    assert verify(S, 1000, body, sig, now=1100)
    assert not verify(S, 1000, b'{"id":"2"}', sig, now=1100)
    assert not verify(b"other", 1000, body, sig, now=1100)
    assert not verify(S, 1000, body, sig, now=5000)          # outside the replay window


def ev(i, entity="o1", v=1):
    return json.dumps({"id": i, "entity": entity, "version": v, "data": {}}).encode()


def test_duplicates_and_stale_events():
    p = Processor()
    assert p.handle(ev("a", v=2)) == "applied"
    assert p.handle(ev("a", v=2)) == "duplicate"
    assert p.handle(ev("b", v=1)) == "stale"
    assert p.handle(ev("c", v=3)) == "applied" and p.state["o1"]["version"] == 3


@pytest.mark.parametrize("raw", [b"not json", b"{}", b'{"id":"x","entity":"e","version":"abc"}'])
def test_poison_pills_are_permanent(raw):
    with pytest.raises(Permanent):
        Processor().handle(raw)


def test_limiter_and_visibility():
    l = Limiter(2)
    assert l.try_acquire() and l.try_acquire() and not l.try_acquire()
    l.release()
    assert l.try_acquire()
    assert visibility_timeout(0.5, 10) >= 10
