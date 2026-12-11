import logging
from threading import Thread, current_thread

import serial

logger = logging.getLogger(__name__)


class SerialPort:
    def __init__(self, port=None, read_callback=None):
        self.read_callback = read_callback
        self.serial = serial.Serial(
            baudrate=115200,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            bytesize=serial.EIGHTBITS,
            timeout=0.01
        )
        self._rx_thread = None
        self._rx_thread_run = False
        if port:
            self.connect(port=port)

    def connect(self, port) -> bool:
        if self.serial.isOpen():
            logger.info('SerialPort already connected.')
            return True
        try:
            self.serial.port = port
            self.serial.open()
            logger.info('SerialPort successfully connected.')
            self._rx_thread = Thread(target=self._rx_thread_fxn, daemon=True, name='RxThread')
            self._rx_thread_run = True
            self._rx_thread.start()
            return True
        except Exception as e:
            logger.warning(e)
            return False

    def is_connected(self) -> bool:
        return self.serial.isOpen()

    RX_JOIN_TIMEOUT = 1.0  # s; the RX thread wakes up every read timeout (10 ms)

    def disconnect(self) -> bool:
        self._rx_thread_run = False
        thread, self._rx_thread = self._rx_thread, None
        if thread is not None and thread is not current_thread():
            thread.join(self.RX_JOIN_TIMEOUT)
            if thread.is_alive():
                logger.warning('RX thread did not end within %.1f s', self.RX_JOIN_TIMEOUT)
        if not self.is_connected():
            logger.info('SerialPort already disconnected.')
            return True
        try:
            self.serial.close()
            logger.info('SerialPort successfully disconnected.')
            return True
        except Exception as e:
            logger.warning(e)
            return False

    def write(self, data: bytes):
        self.serial.write(data)
        logger.debug('TX >> ' + data.hex(sep=' ').upper())

    def set_read_callback(self, callback):
        self.read_callback = callback

    def _read(self) -> bytes | None:
        # read(1) waits up to the port timeout (10 ms) for the first byte, then read_all() takes the rest. Up to
        # 1.1.1 only read_all() was used, which never waits: the RX thread spun without a pause.
        try:
            data = self.serial.read(1)
            if data:
                data += self.serial.read_all() or b''
                logger.debug('RX << ' + str(data.hex(sep=' ').upper()))
                return data
        except Exception as e:  # SerialException, or OSError/TypeError if the port goes away mid-read
            logger.warning('SerialPort lost: %s', e)
            try:
                self.serial.close()
            except Exception:
                pass
        return None

    def _rx_thread_fxn(self):
        while self._rx_thread_run:
            if not self.is_connected():
                # Closed or lost (unplugged): nothing more to read. Up to 1.1.1 the thread spun here until
                # disconnect().
                return
            data = self._read()
            if data and self.read_callback:
                try:
                    self.read_callback(data)
                except Exception:
                    logger.exception('RX handler failed')
