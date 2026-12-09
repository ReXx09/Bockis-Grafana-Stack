"""Persistent, single-operation maintenance jobs. Never retry interrupted work."""
from datetime import datetime, timezone
from pathlib import Path
import json
import secrets
import threading
from .adaptive import atomic_json
from .runtime_log import LOG, job_kind


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Jobs:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.records = []
        if path.exists():
            self.records = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(self.records, list):
                raise ValueError('Job-Verlauf unlesbar')
            changed = False
            for record in self.records:
                if record['status'] in ('queued', 'running'):
                    record.update(status='interrupted', stage='Manager neu gestartet; Ergebnis manuell prüfen', finished=now())
                    changed = True
            if changed:
                self._save()
                LOG.warning('Interrupted maintenance jobs detected; no automatic retry')

    def _save(self):
        atomic_json(self.path, self.records)

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.records))

    def start_locked(self, kind, work, operation_lock):
        """Caller holds operation_lock; ownership transfers only on success."""
        with self.lock:
            record = dict(id=secrets.token_hex(8), kind=kind, status='queued', stage='Wartet', created=now())
            old = self.records
            self.records = [record] + old[:99]
            try:
                self._save()
                thread = threading.Thread(target=self._run, args=(record, work, operation_lock), daemon=True)
                thread.start()
            except Exception:
                self.records = old
                self._save()
                raise
            return dict(record)

    def _change(self, record, **fields):
        with self.lock:
            record.update(fields)
            self._save()

    def _run(self, record, work, operation_lock):
        try:
            self._change(record, status='running', stage='Wird ausgeführt')
            LOG.info('Job %s started', job_kind(record['kind']))
            result = work(lambda stage: self._change(record, stage=stage))
            if record['kind'] == 'alloy-exchange' and result.get('exchange_outcome') != 'updated':
                self._change(record,status='failed',stage='Update fehlgeschlagen; Original wieder aktiv',result=result,finished=now())
                return
            if record['kind'] == 'dashboard-archive-batch' and result.get('archive_outcome') != 'complete':
                self._change(record, status='failed', stage='Archivierung teilweise / nicht bestätigt; Liste neu prüfen', result=result, finished=now())
                LOG.warning('Job %s incomplete; see job history', job_kind(record['kind']))
                return
            self._change(record, status='succeeded', stage='Abgeschlossen', result=result, finished=now())
            LOG.info('Job %s succeeded', job_kind(record['kind']))
        except Exception as exc:
            LOG.warning('Job %s failed; see job history', job_kind(record['kind']))
            # Never persist raw exceptions: Docker responses can contain secrets.
            self._change(record, status='failed', stage='Aktion fehlgeschlagen: '+type(exc).__name__, finished=now())
        finally:
            operation_lock.release()
