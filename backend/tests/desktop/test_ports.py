import socket

from ledger.desktop.ports import free_loopback_port, preferred_loopback_port


def test_the_preferred_port_is_used_when_it_is_free():
    port = free_loopback_port()

    assert preferred_loopback_port(port) == port


def test_a_busy_preferred_port_falls_back_to_another_free_one():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        taken = busy.getsockname()[1]

        port = preferred_loopback_port(taken, wait=0)

    assert port != taken and port > 0


def test_a_port_freed_while_waiting_is_taken():
    busy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    taken = busy.getsockname()[1]

    def previous_app_exits(_seconds):
        busy.close()

    assert preferred_loopback_port(taken, sleep=previous_app_exits) == taken


def test_a_recently_closed_connection_does_not_block_the_port():
    """The last run's sockets linger in TIME_WAIT after it quits; uvicorn can still bind."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen()
    port = server.getsockname()[1]
    client = socket.create_connection(("127.0.0.1", port))
    conn, _ = server.accept()
    conn.close()       # server side closes first, so its end goes to TIME_WAIT
    client.close()
    server.close()

    assert preferred_loopback_port(port, wait=0) == port
