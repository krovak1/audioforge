"""Práce na pozadí: run(funkce, hotovo, chyba)."""
from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal


class _Sig(QObject):
    done = pyqtSignal(object)
    fail = pyqtSignal(object)


class _Job(QRunnable):
    def __init__(self, fn, sig):
        super().__init__()
        self.fn, self.sig = fn, sig

    def run(self):
        try:
            s, v = self.sig.done, self.fn()
        except Exception as e:  # noqa: BLE001 – chyba se předá volajícímu
            s, v = self.sig.fail, e
        try:
            s.emit(v)
        except RuntimeError:    # aplikace se mezitím zavřela
            pass


class _Relay(QObject):
    """Žije v hlavním vlákně, takže se do něj výsledek vždy doručí."""
    def __init__(self, done, fail):
        super().__init__()
        self.done, self.fail = done, fail

    def ok(self, v):
        _alive.discard(self)
        if self.done:
            self.done(v)

    def err(self, e):
        _alive.discard(self)
        if self.fail:
            self.fail(e)


_alive = set()
_pools = {}
SINGLE = {"serial", "identify", "identify-auto", "home", "history", "share", "sc-save"}       # tady jde všechno po jednom


def run(fn, done=None, fail=None, pool="main"):
    p = _pools.get(pool)
    if p is None:
        p = _pools[pool] = QThreadPool()
        p.setMaxThreadCount(1 if pool in SINGLE else 4)
    s, r = _Sig(), _Relay(done, fail)
    r.sig = s
    _alive.add(r)
    s.done.connect(r.ok)
    s.fail.connect(r.err)
    p.start(_Job(fn, s))


def shutdown(ms=3000):
    for k, p in _pools.items():
        if k not in ("serial", "share"):        # zápis do knihovny, historie a fronty se dokončí
            p.clear()
    for p in _pools.values():       # rozdělaný zápis značek se nechá dokončit
        p.waitForDone(ms)
