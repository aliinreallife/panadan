"""Synthetic regression tests for persistent browser sessions and personal API keys."""
import pytest
from server import security

ISSUER = 'https://example.authkit.app'


def setup_store(tmp_path):
    store = security.Store(str(tmp_path / 'auth.sqlite'))
    store.bootstrap('admin', 'synthetic-long-bootstrap-password')
    admin = store.verify_login('admin', 'synthetic-long-bootstrap-password')
    user = store.provision_native_user(ISSUER, 'user_TestOne', 'one@example.test')
    other = store.provision_native_user(ISSUER, 'user_TestTwo', 'two@example.test')
    return store, admin, user, other


def grant(store, admin, user, panels):
    store.update_native_user(user, ISSUER, actor_id=admin, active=True,
                             caps=['calls:read'], fields=['id'], panels=panels)


def test_native_session_idle_and_absolute_limits(tmp_path, monkeypatch):
    store, admin, user, _ = setup_store(tmp_path)
    start = 2_000_000_000
    clock = [start]
    monkeypatch.setattr(security.time, 'time', lambda: clock[0])
    monkeypatch.setattr(security, 'AUTHKIT_SESSION_SECONDS', 90 * 86400)
    monkeypatch.setattr(security, 'AUTHKIT_IDLE_SECONDS', 30 * 86400)
    token, csrf = store.create_session(user, auth_source='authkit')
    local, _ = store.create_session(admin)
    assert store.session(token) is None
    assert store.session(token, auth_source='authkit')['csrf'] == csrf
    for day in (1, 29, 58, 87):
        clock[0] = start + day * 86400
        assert store.session(token, auth_source='authkit')
        assert store.session(local) is None
    clock[0] = start + 90 * 86400
    assert store.session(token, auth_source='authkit') is None
    idle, _ = store.create_session(user, auth_source='authkit')
    clock[0] += 30 * 86400
    assert store.session(idle, auth_source='authkit') is None


def test_personal_api_token_scope_and_revocation(tmp_path):
    store, admin, user, other = setup_store(tmp_path)
    grant(store, admin, user, [])
    with pytest.raises(ValueError):
        store.create_token('denied', 'api:read', 90, user, self_service=True)
    grant(store, admin, user, ['api:tokens:manage'])
    grant(store, admin, other, ['api:tokens:manage'])
    with pytest.raises(ValueError):
        store.create_token('denied', 'api:sensitive', 90, user, self_service=True)
    with pytest.raises(ValueError):
        store.create_token('denied', 'mcp:read', 90, user, self_service=True)
    tid, token = store.create_token('personal', 'api:read', 90, user, self_service=True)
    other_id, other_token = store.create_token('other', 'api:read', 90, other, self_service=True)
    assert store.verify_token(token, 'api:read', 'calls:read')
    assert not store.verify_token(token, 'api:read', 'metrics:read')
    assert not store.verify_token(token, 'api:sensitive')
    assert store.api_token_access(user, token, 'api:read')['fields'] == frozenset({'id'})
    assert [item['id'] for item in store.list_personal_api_tokens(user)] == [tid]
    assert token not in repr(store.list_personal_api_tokens(user))
    assert not store.revoke_personal_api_token(user, other_id)
    assert store.verify_token(other_token, 'api:read')
    assert store.revoke_personal_api_token(user, tid)
    assert not store.verify_token(token, 'api:read')
    _, token = store.create_token('second', 'api:read', 90, user, self_service=True)
    session, _ = store.create_session(user, auth_source='authkit')
    grant(store, admin, user, [])
    assert not store.verify_token(token, 'api:read')
    assert store.session(session, auth_source='authkit') is None
