"""Render the agent guides with synthetic endpoints; no network or credentials."""
from html import unescape
from pathlib import Path
from types import SimpleNamespace
import re

from jinja2 import Environment, FileSystemLoader, select_autoescape
import pytest


ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://example.invalid'


def render(template, **kwargs):
    env = Environment(loader=FileSystemLoader(ROOT / 'templates'),
                      autoescape=select_autoescape(['html']))
    env.globals.update(
        personal_api_allowed=lambda session: True,
        panel_allowed=lambda session, panel: False,
        has_capability=lambda session, cap: False,
    )
    return env.get_template(template).render(
        session={'panel_grants': []}, csrf='synthetic-csrf',
        base_url=ORIGIN, mcp_path='/mcp/', **kwargs)


def prompt_from(html, id):
    match = re.search(r'<pre[^>]*id="' + id + r'"[^>]*>(.*?)</pre>', html, re.S)
    assert match is not None
    return unescape(match.group(1))


def test_rest_agent_guide_uses_supported_endpoints_and_no_live_secret():
    html = render('api.html')
    prompt = prompt_from(html, 'api-agent-prompt')
    assert 'data-copy-id="api-agent-prompt"' in html
    assert ORIGIN + '/api/v1' in prompt
    assert ORIGIN + '/openapi.json' in prompt
    assert 'PANADAN_API_TOKEN' in prompt
    assert 'Authorization: Bearer <token>' in prompt
    for endpoint in ('/calls?limit=20&offset=0', '/calls/{call_id}', '/stats', '/states'):
        assert endpoint in prompt
    assert '/me/access' not in prompt
    assert 'synthetic-csrf' not in prompt


@pytest.mark.parametrize('mode', ['oauth', 'legacy'])
def test_mcp_agent_prompt_matches_configured_auth_mode(mode):
    oauth = SimpleNamespace(mode=mode, resource=ORIGIN + '/mcp/', scope='openid')
    html = render('connect.html', oauth=oauth)
    prompt = prompt_from(html, 'mcp-agent-prompt')
    assert 'data-guide-copy-id="mcp-agent-prompt"' in html
    assert 'Server URL: ' + ORIGIN + '/mcp/' in prompt
    assert 'Streamable HTTP' in prompt and 'get_my_access' in prompt
    assert 'synthetic-csrf' not in prompt
    if mode == 'oauth':
        for tab in ('chatgpt', 'claude', 'gemini', 'other'):
            assert 'data-guide-tab="' + tab + '"' in html
            assert 'data-guide-panel="' + tab + '"' in html
        assert 'Authentication: OAuth' in prompt
        assert 'Requested scope: openid' in prompt
        assert ORIGIN + '/dashboard/mcp-apps' in prompt
        assert 'Authentication: legacy MCP bearer token' not in prompt
    else:
        assert 'Authentication: legacy MCP bearer token' in prompt
        assert 'Authentication: OAuth' not in prompt
        assert 'data-guide-tab="other"' not in html
