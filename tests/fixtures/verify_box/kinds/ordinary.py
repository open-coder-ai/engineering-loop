"""Ordinary tests a verify run meets: files written and renamed in the temp folder, a server on 127.0.0.1."""
import os
import socket
import tempfile
import threading
import unittest


def serve(server):
    """Answer one connection with two bytes, then close it."""
    connection, _ = server.accept()
    with connection:
        connection.sendall(b"hi")


class Ordinary(unittest.TestCase):
    """Run in and out of the verify box; the results must be the same."""

    def test_writes_and_renames_in_the_temp_folder(self):
        folder = tempfile.mkdtemp()
        first, second = os.path.join(folder, "a"), os.path.join(folder, "sub", "b")
        with open(first, "w", encoding="utf-8") as handle:
            handle.write("x")
        os.makedirs(os.path.dirname(second))
        os.rename(first, second)
        self.assertTrue(os.path.exists(second))

    def test_writes_in_the_checkout(self):
        with open("written.txt", "w", encoding="utf-8") as handle:
            handle.write("x")
        os.replace("written.txt", "renamed.txt")
        self.assertTrue(os.path.exists("renamed.txt"))

    def test_a_server_on_loopback(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            threading.Thread(target=serve, args=(server,), daemon=True).start()
            with socket.create_connection(server.getsockname(), timeout=5) as client:
                self.assertEqual(client.recv(2), b"hi")


if __name__ == "__main__":
    unittest.main()
