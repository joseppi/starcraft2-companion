"""Serialize preparation per page and discard stale completions, including errors."""

from PySide6.QtCore import QObject, Qt, QThreadPool

from .importer import Job


class Latest(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.revision = 0
        self.pending = None
        self.queued = None

    def cancel(self):
        self.revision += 1
        self.queued = None

    @property
    def active(self):
        return bool(self.queued or (self.pending and self.running == self.revision))

    def shutdown(self):
        self.cancel()
        if self.pending:
            self.pending.discard = True

    def start(self, work, receive):
        self.cancel()
        self.queued = work, receive, self.revision
        if not self.pending:
            self._run()

    def _run(self):
        work, self.receive, self.running = self.queued
        self.queued = None
        self.pending = Job(work)
        self.pending.result.done.connect(self._done, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(self.pending)

    def _done(self, value, error):
        self.pending = None
        if self.queued:
            self._run()
        elif self.revision == self.running:
            self.receive(value, error)
