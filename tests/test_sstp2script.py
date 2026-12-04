import contextlib
import io
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import sstp2script


class ForwardingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.out_dir = Path(self.temp_dir.name)

    def exchange(self, request: bytes, ssp_port: int = 9821) -> bytes:
        client, server = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(server.close)
        client.settimeout(3)
        client.sendall(request)
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            sstp2script.handle(
                server, self.out_dir, sstp2script.Uuid7(), 108, 3, ssp_port)
        server.shutdown(socket.SHUT_WR)
        result = b""
        while chunk := client.recv(65536):
            result += chunk
        return result

    def test_request_and_response_are_relayed_without_reencoding(self) -> None:
        request = (b"SEND SSTP/1.1\r\nCharset: Shift_JIS\r\nScript: "
                   + "こんにちは".encode("cp932") + b"\\e\r\n\r\n")
        response = b"SSTP/1.1 200 OK\r\nX-SSP: \x82\xa0\r\n\r\n\x00"
        upstream, peer = socket.socketpair()
        self.addCleanup(peer.close)
        captured = []

        def ssp() -> None:
            with peer:
                data = b""
                while len(data) < len(request):
                    data += peer.recv(65536)
                captured.append(data)
                peer.sendall(response[:12])
                peer.sendall(response[12:])

        thread = threading.Thread(target=ssp)
        thread.start()
        self.addCleanup(thread.join, 3)
        with patch("sstp2script.socket.create_connection",
                   return_value=upstream) as connect:
            actual = self.exchange(request, 12345)
        thread.join(3)

        self.assertFalse(thread.is_alive())
        self.assertEqual(captured, [request])
        self.assertEqual(actual, response)
        connect.assert_called_once_with(("127.0.0.1", 12345), timeout=2.0)
        texts = list(self.out_dir.glob("*.txt"))
        self.assertEqual(len(texts), 1)
        self.assertEqual(texts[0].read_text(encoding="utf-8"), "こんにちは")

    def test_non_send_is_forwarded_without_queueing(self) -> None:
        request = b"NOTIFY SSTP/1.1\r\nEvent: OnTest\r\n\r\n"
        response = b"SSTP/1.1 204 No Content\r\n\r\n"
        upstream, peer = socket.socketpair()
        self.addCleanup(peer.close)

        def ssp() -> None:
            with peer:
                peer.recv(65536)
                peer.sendall(response)

        thread = threading.Thread(target=ssp)
        thread.start()
        self.addCleanup(thread.join, 3)
        with patch("sstp2script.socket.create_connection", return_value=upstream):
            self.assertEqual(self.exchange(request), response)
        self.assertEqual(list(self.out_dir.iterdir()), [])

    def test_forwarding_to_a_real_tcp_listener(self) -> None:
        request = b"SEND SSTP/1.1\r\nScript: test\r\n\r\n"
        response = b"SSTP/1.1 200 OK\r\nX-SSP: yes\r\n\r\n"
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(3)
        port = listener.getsockname()[1]
        captured = []

        def ssp() -> None:
            conn, _ = listener.accept()
            with conn:
                data = b""
                while len(data) < len(request):
                    data += conn.recv(65536)
                captured.append(data)
                conn.sendall(response)

        thread = threading.Thread(target=ssp)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.assertEqual(self.exchange(request, port), response)
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(captured, [request])

    def test_connection_failure_returns_local_result(self) -> None:
        cases = (
            (b"SEND SSTP/1.1\r\nScript: test\r\n\r\n",
             b"SSTP/1.1 200 OK\r\n\r\n"),
            (b"NOTIFY SSTP/1.1\r\nEvent: OnTest\r\n\r\n",
             b"SSTP/1.1 400 Bad Request\r\n\r\n"),
        )
        with patch("sstp2script.socket.create_connection",
                   side_effect=ConnectionRefusedError("unavailable")):
            for request, expected in cases:
                with self.subTest(request=request):
                    self.assertEqual(self.exchange(request), expected)
        self.assertEqual(len(list(self.out_dir.glob("*.txt"))), 1)

    def test_no_response_times_out_and_returns_local_result(self) -> None:
        upstream, peer = socket.socketpair()
        self.addCleanup(peer.close)
        with patch("sstp2script.socket.create_connection", return_value=upstream), \
                patch("sstp2script.SSP_TIMEOUT", 0.05):
            self.assertEqual(
                self.exchange(b"SEND SSTP/1.1\r\nScript: test\r\n\r\n"),
                b"SSTP/1.1 200 OK\r\n\r\n")
        self.assertEqual(len(list(self.out_dir.glob("*.txt"))), 1)

    def test_partial_response_is_not_followed_by_fallback(self) -> None:
        request = b"SEND SSTP/1.1\r\nScript: test\r\n\r\n"
        upstream, peer = socket.socketpair()
        self.addCleanup(peer.close)
        peer.sendall(b"SSTP/1.1 200")
        with patch("sstp2script.socket.create_connection", return_value=upstream), \
                patch("sstp2script.SSP_TIMEOUT", 0.05):
            self.assertEqual(self.exchange(request), b"SSTP/1.1 200")


if __name__ == "__main__":
    unittest.main()
