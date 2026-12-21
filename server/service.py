"""Run Uvicorn on a selected local address and port."""

from asyncio import run_coroutine_threadsafe
from contextlib import suppress
import logging
import socket
from threading import Thread
import time

import uvicorn
from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol
from websockets.exceptions import InvalidState

from server.account_app import account_application
from server.network import available_listener


def reserve_listener(listener):
    family = socket.AF_INET6 if listener.address.version == 6 else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        option = getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR)
        sock.setsockopt(socket.SOL_SOCKET, option, 1)
        sock.bind((str(listener.address), listener.port))
        sock.listen(128)
        return sock
    except BaseException:
        sock.close()
        raise


def switch_listener(store, listener, *, persist=True):
    if not available_listener(listener):
        raise ValueError("Wybrany interfejs zmienił adres lub został odłączony.")
    service = Service(store, listener, sock=reserve_listener(listener))
    try:
        if not available_listener(listener):
            raise ValueError("Interfejs został odłączony w trakcie uruchamiania.")
        if persist:
            store.set_listener(listener)
    except BaseException:
        service.close()
        raise
    return service


class LocalWebSocket(WebSocketsSansIOProtocol):
    def shutdown(self):
        try:
            super().shutdown()
        except InvalidState:
            # The peer sent a close frame before the transport disconnect callback ran.
            self.transport.close()


class Service:
    def __init__(self, store, listener, *, sock=None):
        self.listener = listener
        self.socket = sock if sock is not None else reserve_listener(listener)
        self.thread = None
        self.failure = None
        try:
            self.app = account_application(store, listener)
            config = uvicorn.Config(
                self.app, host=str(listener.address), port=listener.port,
                http="h11", ws=LocalWebSocket, lifespan="on", proxy_headers=False, access_log=False,
                server_header=False, log_config=None, timeout_graceful_shutdown=None,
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

    def delete_account(self, ident):
        work = self.app.state.delete_account(ident)
        try:
            pending = run_coroutine_threadsafe(work, self.app.state.loop)
        except RuntimeError:
            work.close()
            raise
        pending.result()

    def retire(self):
        if self.thread is not None:
            loop = getattr(self.app.state, "loop", None)
            if loop is not None:
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(self.app.state.stop_accepting)
            self.server.should_exit = True

    def announce_address(self, url):
        self.app.state.connection_check.cancel()
        self.app.state.address_change = url
        self.app.state.address_signal.emit()

    def close(self):
        self.retire()
        if self.thread is not None:
            if self.thread.ident is not None:
                self.thread.join(timeout=4)
        if self.thread is not None and self.thread.is_alive():
            raise RuntimeError("Serwer nadal kończy operacje. Spróbuj ponownie za chwilę.")
        self.socket.close()
