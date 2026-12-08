"""Opt-in periodic configuration backups; retention applies only to scheduled copies."""
from datetime import datetime, timezone
import json
import math
import threading
import time
from .adaptive import atomic_json

DEFAULT = dict(enabled=False, interval_hours=24, keep=7, next_due=None,
               last_success=None, last_error=None)


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec='seconds') if value is not None else None


class BackupSchedule:
    def __init__(self, manager, clock=time.time):
        self.manager = manager
        self.path = manager.data_dir / 'backup-schedule.json'
        self.clock = clock
        self.lock = threading.RLock()
        self.state = dict(DEFAULT)
        self.invalid = False
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(loaded, dict) or set(loaded) != set(DEFAULT):
                    raise ValueError('invalid schedule')
                self.validate({k: loaded[k] for k in ('enabled','interval_hours','keep')})
                for key in ('next_due','last_success'):
                    v = loaded[key]
                    if v is not None and (type(v) not in (int,float) or not math.isfinite(v) or not 0 <= v <= 253402300799):
                        raise ValueError('invalid timestamp')
                if loaded['enabled'] and loaded['next_due'] is None:
                    raise ValueError('missing deadline')
                if loaded['last_error'] is not None and not isinstance(loaded['last_error'], str):
                    raise ValueError('invalid error')
                self.state = loaded
            except (OSError, ValueError, TypeError, KeyError):
                self.invalid = True

    @staticmethod
    def validate(payload):
        if set(payload) != {'enabled','interval_hours','keep'} or type(payload['enabled']) is not bool:
            raise ValueError('Ungültiger Backup-Zeitplan')
        if type(payload['interval_hours']) is not int or not 1 <= payload['interval_hours'] <= 168:
            raise ValueError('Intervall: 1–168 Stunden')
        if type(payload['keep']) is not int or not 1 <= payload['keep'] <= 90:
            raise ValueError('Aufbewahrung: 1–90 automatische Sicherungen')

    def _save(self, state):
        atomic_json(self.path, state)
        self.state = state

    def snapshot(self):
        with self.lock:
            return {**self.state, 'next_due': timestamp(self.state['next_due']),
                    'last_success': timestamp(self.state['last_success']), 'invalid': self.invalid}

    def configure(self, payload):
        self.validate(payload)
        if payload['enabled'] and not self.manager.config.get('configured'):
            raise ValueError('Zuerst Setup speichern')
        with self.lock:
            # Unchanged options must not push an already scheduled run back.
            changed = self.invalid or any(self.state[k] != payload[k] for k in ('enabled','interval_hours'))
            due = (self.clock() + payload['interval_hours']*3600 if changed else self.state['next_due']) if payload['enabled'] else None
            self._save({**self.state, **payload, 'next_due': due, 'last_error': None})
            self.invalid = False
            return self.snapshot()

    def _work(self, stage):
        try:
            result = self.manager.backups.create(stage, origin='scheduled')
            stage('Aufbewahrung prüfen')
            # A successfully created new copy is the prerequisite to any pruning.
            result.update(self.manager.backups.prune_scheduled(self.state['keep'], result['backup_id']))
        except Exception as exc:
            with self.lock:
                self._save({**self.state, 'last_error': type(exc).__name__, 'next_due': self.clock()+900})
            raise
        with self.lock:
            self._save({**self.state, 'last_success': self.clock(), 'last_error': None,
                        'next_due': self.clock()+self.state['interval_hours']*3600})
        return result

    def tick(self):
        # The same operation lock protects manual operations, adaptive sync and schedule changes.
        if not self.manager.operation_lock.acquire(blocking=False):
            return False
        transferred = False
        try:
            with self.lock:
                if (self.invalid or not self.state['enabled'] or not self.manager.config.get('configured')
                        or self.clock() < self.state['next_due']):
                    return False
                # Persist next attempt before launch: after a crash do not replay immediately.
                self._save({**self.state, 'next_due': self.clock()+self.state['interval_hours']*3600})
                self.manager.jobs.start_locked('scheduled-backup', self._work, self.manager.operation_lock)
                transferred = True
                return True
        finally:
            if not transferred:
                self.manager.operation_lock.release()

    def run(self, stop: threading.Event):
        while not stop.is_set():
            try:
                self.tick()
            except Exception as exc:
                # Never print raw paths, credentials or Docker replies.
                print('Backup-Zeitplan: '+type(exc).__name__, flush=True)
            stop.wait(30)
