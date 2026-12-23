import json
from http.server import BaseHTTPRequestHandler, HTTPServer

USERS = {"1": {"name": "Ada", "mail": "ada@example.com"}}


def user(path):
    """Return the status and body of GET /users/{id}."""
    found = USERS.get(path.removeprefix("/users/"))
    return (200, found) if found else (404, {"error": "no such user"})


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, body = user(self.path)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
