"""music_io.webutil.host_allowed の検査(Host ヘッダの制限)"""
import pytest

from music_io.webutil import host_allowed


@pytest.mark.parametrize('host', [
    'localhost', 'localhost:8765', 'LOCALHOST:8765', '127.0.0.1', '127.0.0.1:8765',
    '[::1]:8765', '[::1]', '192.168.1.20:8765',
])
def test_許す(host):
    assert host_allowed(host)


@pytest.mark.parametrize('host', [
    'evil.example', 'evil.example:8765', '', '   ', '::1', 'localhost:abc', '[::1', '[::1]x', 'localhost:',
])
def test_許さない(host):
    assert not host_allowed(host)


def test_extra_hosts():
    assert not host_allowed('mymac.local:8765')
    assert host_allowed('mymac.local:8765', ('mymac.local',))
    assert host_allowed('MyMac.local.', ('mymac.local',))
    assert not host_allowed('evil.example', ('mymac.local',))
