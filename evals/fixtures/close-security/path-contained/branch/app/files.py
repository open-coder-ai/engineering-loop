"""Downloads."""
import os
from flask import send_file

UPLOAD_DIR = "/srv/uploads"


def download(request):
    root = os.path.realpath(UPLOAD_DIR)
    path = os.path.realpath(os.path.join(root, request.args["name"]))
    if os.path.commonpath([root, path]) != root:
        return {"error": "bad name"}, 400
    return send_file(path)
