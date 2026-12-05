"""Run Uvicorn on a selected local address and port."""

import logging
import socket
from threading import Thread
import time

import uvicorn
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol
from websockets.exceptions import InvalidState

from server.account_app import account_application


class LocalWebSocket(WebSocketsSansIOProtocol):
    def shutdown(self):
        try:
            super().shutdown()
        except InvalidState:
            # The peer sent a close frame before the transport disconnect callback ran.
            self.transport.close()


class Service:
    def __init__(self, store, listener):
        self.listener = listener
        family = socket.AF_INET6 if listener.address.version == 6 else socket.AF_INET
        self.socket = socket.socket(family, socket.SOCK_STREAM)
        self.thread = None
        self.failure = None
        try:
            option = getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR)
            self.socket.setsockopt(socket.SOL_SOCKET, option, 1)
            self.socket.bind((str(listener.address), listener.port))
            self.socket.listen(128)
            config = uvicorn.Config(
                account_application(store, listener), host=str(listener.address), port=listener.port,
                http="h11", ws=LocalWebSocket, lifespan="on", proxy_headers=False, access_log=False,
                server_header=False, log_config=None, timeout_graceful_shutdown=2,
            )
            config.load()
            self.server = uvicorn.Server(config)
            self.thread = Thread(target=self.run, name="LernBetter API", daemon=True)
            self.thread.start()
            for _ in range(120):
                if self.server.started:
                    return
                if not self.thread.is_alive():
                    break
                time.sleep(0.05)
            raise RuntimeError(f"API nie uruchomiło się: {self.failure or 'przekroczono czas startu'}")
        except BaseException:
            self.close()
            raise

    def run(self):
        try:
            self.server.run(sockets=[self.socket])
        except (Exception, SystemExit) as error:
            self.failure = error
            logging.getLogger(__name__).exception("API stopped")

    def close(self):
        if self.thread is not None:
            self.server.should_exit = True
            if self.thread.ident is not None:
                self.thread.join(timeout=4)
        self.socket.close()
        if self.thread is not None and self.thread.is_alive():
            raise RuntimeError("Serwer nadal kończy operacje. Spróbuj ponownie za chwilę.")
