"""Authenticated encryption for account attachments."""

from io import BytesIO
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from starlette.responses import FileResponse, Response


class PrivateMedia:
    def __init__(self, path, key):
        self.path = path
        self.key = key

    def is_file(self):
        return self.path.is_file()

    def read_bytes(self):
        sealed = self.path.read_bytes()
        try:
            return AESGCM(self.key).decrypt(sealed[:12], sealed[12:], self.path.name.encode("ascii"))
        except (InvalidTag, ValueError) as error:
            raise OSError("Załącznik jest uszkodzony.") from error

    def open(self, mode="rb"):
        if mode != "rb":
            raise ValueError("Załącznik można otworzyć wyłącznie do odczytu.")
        return BytesIO(self.read_bytes())

    def seal(self, data):
        nonce = os.urandom(12)
        return nonce + AESGCM(self.key).encrypt(nonce, data, self.path.name.encode("ascii"))


def media_response(path, *, media_type):
    if isinstance(path, bytes):
        return Response(path, media_type=media_type)
    if isinstance(path, PrivateMedia):
        return Response(path.read_bytes(), media_type=media_type)
    return FileResponse(path, media_type=media_type)
