"""Modbus TCP, just the four function codes this project needs (3, 4, 6 and 16)."""
import socket
import socketserver
import struct


class ModbusError(Exception):
    pass


def signed(x):
    return x - 65536 if x > 32767 else x


def read_exact(sock, n):
    data = b""
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise ConnectionError("connection closed")
        data += part
    return data


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(60)
        try:
            while True:
                head = read_exact(self.request, 7)
                tid, protocol, length, unit = struct.unpack(">HHHB", head)
                if protocol != 0 or not 2 <= length <= 254:
                    return
                pdu = read_exact(self.request, length - 1)
                reply = self.answer(pdu)
                self.request.sendall(struct.pack(">HHHB", tid, 0, len(reply) + 1, unit) + reply)
        except (ConnectionError, TimeoutError, OSError):
            return

    def answer(self, pdu):
        code = pdu[0]
        bank = self.server.bank

        def error(n):
            return bytes([code | 0x80, n])
        try:
            if code in (3, 4):
                start, count = struct.unpack(">HH", pdu[1:])
                if not 1 <= count <= 125:
                    return error(3)
                values = bank.read(start, count)
                return struct.pack(f">BB{count}H", code, 2 * count, *[v & 0xFFFF for v in values])
            if code == 6:
                address, value = struct.unpack(">HH", pdu[1:])
                bank.write(address, [signed(value)])
                return pdu
            if code == 16:
                start, count, size = struct.unpack(">HHB", pdu[1:6])
                if not 1 <= count <= 123 or size != 2 * count or len(pdu) != 6 + size:
                    return error(3)
                bank.write(start, [signed(v) for v in struct.unpack(f">{count}H", pdu[6:])])
                return pdu[:5]
            return error(1)
        except struct.error:
            return error(3)
        except KeyError:          # no such register, or it is read-only
            return error(2)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, bank):
        self.bank = bank
        super().__init__(address, Handler)


class Client:
    def __init__(self, host, port, unit=255, timeout=2):
        self.address, self.unit, self.timeout = (host, port), unit, timeout
        self.sock, self.tid = None, 0

    def close(self):
        if self.sock:
            self.sock.close()
            self.sock = None

    def ask(self, pdu):
        try:
            if not self.sock:
                self.sock = socket.create_connection(self.address, self.timeout)
            self.tid = (self.tid + 1) & 0xFFFF
            self.sock.sendall(struct.pack(">HHHB", self.tid, 0, len(pdu) + 1, self.unit) + pdu)
            tid, _, length, _ = struct.unpack(">HHHB", read_exact(self.sock, 7))
            if tid != self.tid or not 2 <= length <= 254:
                raise ConnectionError("reply does not match the request")
            reply = read_exact(self.sock, length - 1)
        except OSError:
            self.close()
            raise
        if reply[0] & 0x80:
            raise ModbusError(f"the PLC refused the request (code {reply[1]})")
        return reply

    def read(self, start, count):
        reply = self.ask(struct.pack(">BHH", 3, start, count))
        return [signed(v) for v in struct.unpack(f">{count}H", reply[2:])]

    def write(self, address, value):
        self.ask(struct.pack(">BHH", 6, address, value & 0xFFFF))
