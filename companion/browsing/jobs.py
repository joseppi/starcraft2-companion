"""Per-window offline jobs. Only the most recent request on a channel can update Qt."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

from PySide6.QtCore import QObject, Qt, Signal


class Jobs(QObject):
    finished = Signal(str, object)
    progress = Signal(int)

    def __init__(self, parent, *, max_workers=3):
        super().__init__(parent)
        self.pool = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="companion-replay"
        )
        self.tasks = {}
        self.closed = Event()
        self.finished.connect(self.receive, Qt.ConnectionType.QueuedConnection)

    def submit(self, name, operation, done, failed):
        if self.closed.is_set():
            return
        self.cancel(name)
        future = self.pool.submit(operation)
        self.tasks[name] = (future, done, failed)

        def completed(result):
            if not self.closed.is_set() and not result.cancelled():
                try:
                    self.finished.emit(name, result)
                except RuntimeError:
                    # Qt may have released the window while decoding the last file.
                    return

        future.add_done_callback(completed)

    def receive(self, name, future):
        task = self.tasks.get(name)
        if not task or task[0] is not future or self.closed.is_set():
            return
        self.tasks.pop(name)
        if error := future.exception():
            task[2](error)
        else:
            task[1](future.result())

    def cancel(self, name):
        if task := self.tasks.pop(name, None):
            task[0].cancel()

    def shutdown(self, *, wait=True):
        self.closed.set()
        self.tasks.clear()
        self.pool.shutdown(wait=wait, cancel_futures=True)
