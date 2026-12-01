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


def test_personal_api_permission_implies_docs_only():
    grants = {'api:tokens:manage'}
    assert security.native_panel_granted(grants, 'api:docs')
    assert security.native_panel_granted(grants, 'api:tokens:manage')
    for panel in ('system:read', 'activity:read', 'operators:manage',
                  'connect:read', 'tokens:manage', 'users:manage', 'mcp:use'):
        assert not security.native_panel_granted(grants, panel)
    assert security.native_panel_granted({'api:docs'}, 'api:docs')
    assert not security.native_panel_granted({'api:docs'}, 'api:tokens:manage')
    assert not security.native_panel_granted(set(), 'api:docs')


def test_native_integration_picker_preserves_distinct_form_grants():
    from pathlib import Path
    from jinja2 import Environment, FileSystemLoader
    from server.permission_catalog import PERMISSION_CATEGORIES, ADMIN_ONLY

    # Render just the macro declarations; no real account or reporting data.
    source = (Path(__file__).resolve().parents[1] / 'templates' / 'users.html').read_text()
    macros = source[source.index('{% macro permission_help'):source.index('{% macro field_picker')]
    env = Environment(autoescape=True)
    module = env.from_string(macros).make_module({
        'permission_categories': PERMISSION_CATEGORIES,
        'admin_only_caps': ADMIN_ONLY,
        'native_panels': security.NATIVE_PANEL_GRANTS,
    })
    selected = {'api:tokens:manage', 'api:docs'}
    html = module.grant_picker({'mcp:use'}, selected)
    integration = html[html.index('access-category--integrations'):html.index('access-category--administration')]
    assert 'name="grants" value="mcp:use"' in integration
    assert 'name="panels" value="api:tokens:manage" checked' in integration
    assert 'name="panels" value="api:docs" checked' in integration
    assert 'name="panels" value="connect:read"' in integration
    assert 'value="system:read"' not in integration
    assert 'name="panels"' not in module.grant_picker({'mcp:use'})
    admin = module.panel_picker(['system:read', 'activity:read', 'operators:manage'], {'system:read'})
    assert 'name="panels" value="system:read" checked' in admin
    assert 'api:tokens:manage' not in admin and 'api:docs' not in admin
