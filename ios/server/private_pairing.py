"""Owner-initiated short-lived, single-use HTTPS pairing for the private library."""

from pathlib import Path
import contextlib, fcntl, hashlib, hmac, json, os, re, secrets, stat, tempfile, time  # noqa: E401

CODE_TTL = 600
ATTEMPTS = 5


def paths(private, test_port=None):
    root = Path(private).resolve()
    suffix = "-test-" + str(int(test_port)) if test_port else ""
    return root / (".pair-code" + suffix + ".json"), root / (".pair-code" + suffix + ".lock")


@contextlib.contextmanager
def lock(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        st = os.fstat(fd)
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o600 or not stat.S_ISREG(st.st_mode):
            raise PermissionError("Unsafe pairing lock")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _atomic(path, data):
    fd, tmp = tempfile.mkstemp(prefix=".pair-code-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def digest(key, salt, code):
    return hmac.new(
        key.encode(), ("pico-private-owner-pair-v1:" + salt + ":" + code).encode(), hashlib.sha256
    ).hexdigest()


def issue(private, key, test_port=None):
    if not key:
        raise PermissionError("Private library key unavailable")
    code = f"{secrets.randbelow(10**8):08d}"
    salt = secrets.token_hex(16)
    path, lockfile = paths(private, test_port)
    with lock(lockfile):
        _atomic(
            path,
            {"salt": salt, "digest": digest(key, salt, code), "expires": time.time() + CODE_TTL, "attempts": ATTEMPTS},
        )
    return code


def redeem(private, key, code, test_port=None):
    if not key or not isinstance(code, str) or not re.fullmatch(r"[0-9]{8}", code):
        return False
    path, lockfile = paths(private, test_port)
    with lock(lockfile):
        try:
            if path.is_symlink():
                return False
            st = path.stat()
            if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o600 or not stat.S_ISREG(st.st_mode):
                return False
            record = json.loads(path.read_text())
            if (
                not isinstance(record, dict)
                or record["expires"] < time.time()
                or not 1 <= record["attempts"] <= ATTEMPTS
            ):
                path.unlink(missing_ok=True)
                return False
            valid = hmac.compare_digest(record["digest"], digest(key, record["salt"], code))
            if valid or record["attempts"] == 1:
                path.unlink(missing_ok=True)
            else:
                record["attempts"] -= 1
                _atomic(path, record)
            return valid
        except (OSError, ValueError, TypeError, KeyError):
            return False
