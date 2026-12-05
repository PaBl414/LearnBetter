"""Store the installation key using the host's local access controls."""

from hashlib import sha256
import os
from pathlib import Path
import secrets
import stat

from server.windows_keys import dpapi


def xdg_home(variable, fallback):
    value = os.environ.get(variable)
    if value and Path(value).is_absolute():
        return Path(value)
    return Path.home() / fallback


def default_data_dir():
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "LernBetter"
    return xdg_home("XDG_DATA_HOME", ".local/share") / "LernBetter"


def installation_key_path(root):
    if os.name == "nt":
        directory = default_data_dir() / "PrivateKeys"
        suffix = ".dpapi"
    else:
        directory = xdg_home("XDG_CONFIG_HOME", ".config") / "LernBetter" / "PrivateKeys"
        suffix = ".key"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OSError(f"Katalog kluczy musi należeć do użytkownika i mieć prywatne uprawnienia: {directory}")
    ident = sha256(os.path.normcase(str(root.resolve())).encode()).hexdigest()
    return directory / (ident + suffix)


def write_installation_key(path, key):
    if os.name == "nt":
        protected = dpapi(key, protect=True)
        with path.open("xb") as file:
            file.write(protected)
        return
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(key)
            file.flush()
            os.fsync(file.fileno())
    except OSError:
        path.unlink(missing_ok=True)
        raise


def installation_key(root):
    path = installation_key_path(root)
    if not path.exists():
        if (root / "accounts.sqlite3").exists():
            raise RuntimeError("Brakuje klucza do istniejącej bazy kont.")
        write_installation_key(path, secrets.token_bytes(32))
    if os.name == "nt":
        return dpapi(path.read_bytes(), protect=False)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OSError(f"Klucz musi być prywatnym plikiem właściciela: {path}")
        key = file.read(33)
    if len(key) != 32:
        raise ValueError("Nieprawidłowy klucz bazy kont.")
    return key
