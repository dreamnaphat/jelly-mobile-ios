import pytest

from jelly_mobile import store as st
from jelly_mobile.store import Store, StoreError


@pytest.fixture
def clock():
    return [1_000_000.0]


@pytest.fixture
def store(clock):
    return Store(":memory:", now=lambda: clock[0])


def test_invite_works_once(store):
    code, _ = store.create_invite("A")
    m = store.login_line("U1", "หมอ", code)
    assert m.page == "A"
    with pytest.raises(StoreError) as e:
        store.login_line("U2", "คนอื่น", code)
    assert e.value.code == "invite_required"
    assert store.login_line("U1", "หมอ", None) == m      # coming back needs no invite


def test_expired_and_missing_invites_are_refused(store, clock):
    code, _ = store.create_invite("B")
    clock[0] += st.INVITE_TTL_S + 1
    for bad in (code, None, "", "nope"):
        with pytest.raises(StoreError):
            store.login_line("U1", "x", bad)
    assert store.members() == []


def test_member_limit_keeps_the_invite_unused(store):
    for i in range(st.MAX_MEMBERS):
        store.add_member(f"m{i}", "B")
    code, _ = store.create_invite("B")
    with pytest.raises(StoreError) as e:
        store.login_line("U1", "x", code)
    assert e.value.code == "full"
    store.remove_member(store.members()[0].id)
    assert store.login_line("U1", "x", code).page == "B"


def test_token_expires_and_dies_with_the_member(store, clock):
    m = store.add_member("x", "B")
    a, b = store.issue_token(m.id), store.issue_token(m.id)
    assert store.member_for_token(a) == m
    clock[0] += st.TOKEN_TTL_S + 1
    assert store.member_for_token(a) is None
    c = store.issue_token(m.id)
    store.remove_member(m.id)
    assert store.member_for_token(b) is None and store.member_for_token(c) is None


def test_secrets_are_not_stored_in_the_clear(tmp_path):
    s = Store(tmp_path / "x.db")
    token = s.issue_token(s.add_member("x", "admin").id)
    code, _ = s.create_invite("A")
    s.close()
    raw = (tmp_path / "x.db").read_bytes()
    assert token.encode() not in raw and code.encode() not in raw
