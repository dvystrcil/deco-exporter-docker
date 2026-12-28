"""What the router receives when the REAL library client meets a sick Deco.

tplinkrouterc6u 5.42.0 added its own retries to TPLinkDecoClient: up to three
tries on a timeout, and a new login plus a second try after an error answer.
The poller already allows exactly one retry per poll, and never retries
device_list (the call reported to interrupt wireless backhaul, homelab#1931
AC8). These tests count requests on the wire, so a library upgrade cannot
quietly multiply them.
"""

import pytest

from conftest import CLIENT_LIST, DEVICE_LIST, default_responses
from deco_exporter.poller import Poller
from fake_deco import ERROR, LOGIN, STALL, FakeDeco
from test_exporter import cfg

TIMEOUT = 0.3


@pytest.fixture
def deco():
    with FakeDeco(default_responses(), stall_s=3 * TIMEOUT) as d:
        yield d


def poll(deco, **kw):
    p = Poller(cfg(host=deco.url, timeout=TIMEOUT, **kw))
    p.poll_once()
    return p.snapshot()


def test_the_real_client_logs_in_and_reads(deco):
    s = poll(deco, mesh_enabled=True)
    assert s.success and s.clients and s.mesh_success and s.mesh_nodes
    assert deco.count(LOGIN) == 1


@pytest.mark.parametrize("fault", [ERROR, STALL])
def test_a_failed_device_list_is_sent_once(deco, fault):
    deco.faults[DEVICE_LIST] = fault
    s = poll(deco, mesh_enabled=True)
    assert s.success and s.mesh_success is False
    assert deco.count(DEVICE_LIST) == 1
    assert deco.count(LOGIN) == 1, "no new login for the risky call"


@pytest.mark.parametrize("fault", [ERROR, STALL])
def test_a_failed_read_is_retried_once_per_poll(deco, fault):
    deco.faults[CLIENT_LIST] = fault
    assert not poll(deco).success
    assert deco.count(CLIENT_LIST) == 2
    assert deco.count(LOGIN) == 2


def test_a_stalled_login_is_retried_once_per_poll(deco):
    deco.faults[LOGIN] = STALL
    assert not poll(deco).success
    assert deco.count(LOGIN) == 2
