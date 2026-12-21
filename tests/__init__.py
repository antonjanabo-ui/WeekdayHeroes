"""The tests run without the network: a connection to anywhere but this computer is refused."""

import socket
import sys

_connect = socket.socket.connect


def _this_computer_only(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ("127.0.0.1", "::1", "localhost"):
        sys.stderr.write("tests: refused a network connection to %s\n" % (address[0],))
        raise OSError("the tests do not use the network")
    return _connect(sock, address)


socket.socket.connect = _this_computer_only
