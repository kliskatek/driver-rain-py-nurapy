"""The driver's threads, without a module: pyserial's port is replaced by a fake one."""
import threading
import time

import pytest
from serial.serialutil import SerialException

import nurapy.transport.serial as transport
from nurapy import NurAPY


class FakePort:
    """Stands in for serial.Serial: read(1) waits the port timeout like the real one."""
    instances = []

    def __init__(self, **kwargs):
        self.timeout = kwargs.get('timeout', 0.01)
        self.port = None
        self.opened = False
        self.reads = 0
        self.lost = False
        FakePort.instances.append(self)

    def open(self):
        self.opened = True

    def close(self):
        self.opened = False

    def isOpen(self):
        return self.opened

    def read(self, n=1):
        self.reads += 1
        if self.lost:
            raise SerialException('ClearCommError failed')
        time.sleep(self.timeout)
        return b''

    def read_all(self):
        self.reads += 1                 # never waits, like the real one
        if self.lost:
            raise SerialException('ClearCommError failed')
        return b''

    def write(self, data):
        pass


def driver_threads():
    return [t for t in threading.enumerate() if t.name in ('RxThread', 'CallbackThread') and t.is_alive()]


@pytest.fixture
def nur(monkeypatch):
    FakePort.instances = []
    monkeypatch.setattr(transport.serial, 'Serial', FakePort)
    n = NurAPY()
    yield n
    n.disconnect()


def test_no_thread_until_connected():
    before = len(driver_threads())
    NurAPY()
    assert len(driver_threads()) == before


def test_connect_disconnect_leaves_no_threads(nur):
    before = len(driver_threads())
    for _ in range(5):
        assert nur.connect('COM9')
        assert len(driver_threads()) == before + 2
        assert nur.disconnect()
    assert len(driver_threads()) == before


def test_connect_twice_closes_the_first_port(nur):
    before = len(driver_threads())
    nur.connect('COM9')
    nur.connect('COM9')
    assert not FakePort.instances[0].opened and FakePort.instances[1].opened
    assert len(driver_threads()) == before + 2


def test_rx_thread_does_not_spin(nur):
    nur.connect('COM9')
    port = FakePort.instances[0]
    time.sleep(0.3)
    assert port.reads < 60          # ~30 reads of 10 ms; 1.1.1 did thousands


def test_lost_port_ends_the_rx_thread_and_disconnect_still_cleans_up(nur):
    before = len(driver_threads())
    nur.connect('COM9')
    FakePort.instances[0].lost = True
    deadline = time.monotonic() + 1
    while nur.is_connected() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not nur.is_connected()
    time.sleep(0.05)
    assert len(driver_threads()) == before + 1          # the RX thread has ended, the callback thread waits
    assert nur.disconnect()
    assert len(driver_threads()) == before


def test_callback_exception_does_not_stop_notifications(nur):
    got = []

    def callback(notification, tags):
        got.append(notification)
        if notification == 1:
            raise RuntimeError('app bug')

    nur.set_notification_callback(callback)
    nur.connect('COM9')
    for n in (1, 2):
        nur._rx_handler.notification_queue.put((n, []))
    deadline = time.monotonic() + 1
    while len(got) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert got == [1, 2]


def test_no_notification_after_disconnect(nur):
    got = []
    release = threading.Event()

    def slow(notification, tags):
        got.append(notification)
        release.wait(0.2)

    nur.set_notification_callback(slow)
    nur.connect('COM9')
    for n in range(5):
        nur._rx_handler.notification_queue.put((n, []))
    time.sleep(0.05)
    nur.disconnect()
    seen = len(got)
    time.sleep(0.3)
    assert len(got) == seen < 5
