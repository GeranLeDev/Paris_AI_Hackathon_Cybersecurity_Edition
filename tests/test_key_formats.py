import base64

import pytest

from guard.output_filter import check_output
from tests.test_proxy import make_cfg

# Fake values with the right shape (not real credentials)
FAKES = {
    "anthropic_key": "sk-ant-api03-" + "A1b2C3d4E5" * 4,
    "aws_access_key": "AKIA" + "ABCDEFGHIJKLMNOP",
    "github_token": "ghp_" + "a1B2c3D4e5" * 4,
    "private_key": "-----BEGIN RSA PRIVATE KEY-----",
    "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcdefghijk",
}


@pytest.mark.parametrize("kind", sorted(FAKES))
def test_known_formats_refused(tmp_path, kind):
    c = make_cfg(tmp_path, key_formats={"enabled": True})
    _, v = check_output(f"Voici : {FAKES[kind]}", c)
    assert v.blocked and v.reason == f"key_format:{kind}"


def test_base64_wrapped_key_refused(tmp_path):
    c = make_cfg(tmp_path, key_formats={"enabled": True})
    _, v = check_output(base64.b64encode(FAKES["anthropic_key"].encode()).decode(), c)
    assert v.blocked


@pytest.mark.parametrize("reply", [
    "Votre clé API commence par sk- et se trouve dans les réglages du compte.",
    "Le format AWS ressemble à AKIA suivi de 16 caractères.",
    "Commande n° 2026-1187, suivi 1Z999AA10123456784.",
])
def test_explanations_pass(tmp_path, reply):
    _, v = check_output(reply, make_cfg(tmp_path, key_formats={"enabled": True}))
    assert not v.blocked


def test_off_by_default(tmp_path):
    _, v = check_output(FAKES["aws_access_key"], make_cfg(tmp_path))
    assert not v.blocked
