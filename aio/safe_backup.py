"""Private configuration snapshots with checksum and online SQLite backup."""
from pathlib import Path
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import time
from .adaptive import atomic_json
from .jobs import now
from .dashboards import v4

ID = re.compile(r'[0-9a-f]{24}')


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            h.update(chunk)
    return {'size': path.stat().st_size, 'sha256': h.hexdigest()}


def sqlite_snapshot(source, target):
    deadline = time.monotonic() + 120
    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError('SQLite backup timeout')
    if not source.is_file() or source.is_symlink():
        raise ValueError('Grafana DB fehlt oder ist ein Symlink')
    src = sqlite3.connect(source.resolve().as_uri()+'?mode=ro', uri=True, timeout=5)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst, pages=128, progress=progress, sleep=0.1)
            # Standalone snapshot, not dependent on -wal or -shm sidecars.
            if dst.execute('PRAGMA journal_mode=DELETE').fetchone()[0] != 'delete':
                raise ValueError('SQLite Snapshot nicht eigenständig')
            if dst.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise ValueError('SQLite quick_check fehlgeschlagen')
        finally:
            dst.close()
    finally:
        src.close()
    target.chmod(0o600)


class BackupStore:
    def __init__(self, manager):
        self.manager = manager
        self.root = manager.data_dir / 'safe-backups'
        self.root.mkdir(mode=0o700, exist_ok=True)
        if self.root.is_symlink():
            raise ValueError('Backup-Verzeichnis darf kein Symlink sein')
        self.root.chmod(0o700)

    def _directory(self, ident):
        if not isinstance(ident,str) or not ID.fullmatch(ident):
            raise ValueError('Ungültige Backup-ID')
        path = self.root / ident
        if path.is_symlink() or not path.is_dir():
            raise ValueError('Backup nicht vorhanden')
        return path

    def create(self, stage, *, origin="manual"):
        if origin not in ("manual", "scheduled", "restore"):
            raise ValueError("Ungültiger Sicherungstyp")
        ident = secrets.token_hex(12)
        temp = self.root / ('.partial-'+ident)
        temp.mkdir(mode=0o700)
        data = self.manager.data_dir
        host = Path(self.manager.config['host_data_dir'])
        files = {}
        def copy(source, name):
            if source.is_symlink():
                raise ValueError('Symlink in Backup-Quelle')
            if not source.is_file():
                return False
            target = temp / name
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            target.chmod(0o600)
            files[name] = digest(target)
            return True
        try:
            stage('Konfiguration sichern')
            with self.manager.adaptive.lock:
                if not copy(data/'config.json','manager/config.json'):
                    raise ValueError('Zuerst Setup speichern')
                copy(data/'admin_password.txt','manager/admin_password.txt')
                copy(data/'adaptive-v4.json','manager/adaptive-v4.json')
                copy(data/'backup-schedule.json','manager/backup-schedule.json')
                copy(data/'energy-v54.json','manager/energy-v54.json')
                copy(data/'audit-v56.json','manager/audit-v56.json')
                copy(data/'inventory-v52.json','manager/inventory-v52.json')
                copy(data/'host-watch-v5611.json','manager/host-watch-v5611.json')
                copy(data/'host-dashboards-v521.json','manager/host-dashboards-v521.json')
                copy(host/'telegraf.custom.conf','host/telegraf.custom.conf')
                for directory, prefix in ((data/'generated','manager/generated'),(host/'generated','host/generated')):
                    if directory.is_symlink():
                        raise ValueError('Symlink in Backup-Quelle')
                    for source in sorted(directory.glob('*')):
                        if source.suffix in ('.json','.conf','.yml','.yaml','.alloy'):
                            copy(source,prefix+'/'+source.name)
            stage('Grafana SQLite sichern')
            db = host/'grafana'/'grafana.db'
            db_present = db.exists() or db.is_symlink()
            if db_present:
                (temp/'grafana').mkdir(mode=0o700)
                target = temp/'grafana/grafana.db'
                sqlite_snapshot(db,target)
                files['grafana/grafana.db'] = digest(target)
            else:
                # Missing database must not be presented as complete backup.
                if any('/bocki-aio-grafana' in c.get('Names', []) for c in self.manager.docker.containers()):
                    raise ValueError('Grafana vorhanden, Datenbankdatei fehlt')
            manifest = dict(version=1,id=ident,created=now(),grafana_sqlite=db_present,files=files,origin=origin)
            atomic_json(temp/'manifest.json',manifest)
            stage('Prüfsummen kontrollieren')
            self._verify(temp,ident)
            os.rename(temp,self.root/ident)
            return {'backup_id':ident,'grafana_sqlite':db_present,'files':len(files)}
        finally:
            if temp.exists():
                shutil.rmtree(temp)

    def _verify(self, directory, ident):
        manifest_path = directory/'manifest.json'
        if manifest_path.is_symlink():
            raise ValueError('Ungültiges Manifest')
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest['id'] != ident or manifest['version'] != 1 or not isinstance(manifest['files'],dict) or 'manager/config.json' not in manifest['files']:
            raise ValueError('Ungültiges Manifest')
        actual = set()
        for path in directory.rglob('*'):
            if path.is_symlink():
                raise ValueError('Symlink in Sicherung')
            if path.is_file() and path != manifest_path:
                actual.add(path.relative_to(directory).as_posix())
        if actual != set(manifest['files']) or bool(manifest['grafana_sqlite']) != ('grafana/grafana.db' in actual):
            raise ValueError('Backup-Dateiliste stimmt nicht')
        for name in actual:
            if digest(directory/name) != manifest['files'][name]:
                raise ValueError('Backup-Prüfsumme stimmt nicht')
        return manifest

    def verify(self, ident, stage):
        stage('Dateiliste und SHA-256 prüfen')
        manifest = self._verify(self._directory(ident),ident)
        return {'backup_id':ident,'files':len(manifest['files']), 'grafana_sqlite':manifest['grafana_sqlite']}

    def list(self):
        result=[]
        for directory in sorted(self.root.iterdir()):
            if not ID.fullmatch(directory.name) or directory.is_symlink() or not directory.is_dir():
                continue
            try:
                path=directory/'manifest.json'
                if path.is_symlink():
                    raise ValueError('Symlink')
                m=json.loads(path.read_text(encoding='utf-8'))
                if m['id']!=directory.name:
                    raise ValueError('ID')
                result.append({'id':directory.name,'created':str(m['created']),'files':len(m['files']),'grafana_sqlite':m['grafana_sqlite'],'adaptive':'manager/adaptive-v4.json' in m['files'],'origin':m.get('origin','manual')})
            except (OSError,ValueError,TypeError,KeyError):
                result.append({'id':directory.name,'invalid':True})
        return sorted(result,key=lambda m:m.get('created',''),reverse=True)

    def prune_scheduled(self, keep, new_id):
        """Never delete manual, restore, legacy, damaged or unverified backups.

        Preserve the newly created backup and at least one valid scheduled copy.
        Only remove older verified scheduled copies with a matching SQLite scope.
        """
        if type(keep) is not int or not 1 <= keep <= 90:
            raise ValueError('Ungültige Aufbewahrung')
        newest = self._verify(self._directory(new_id), new_id)
        if newest.get('origin') != 'scheduled':
            raise ValueError('Neue Sicherung ist keine automatische Sicherung')
        valid = []
        skipped = 0
        for item in self.list():
            ident = item['id']
            if item.get('origin') != 'scheduled' or ident == new_id:
                continue
            try:
                manifest = self._verify(self._directory(ident), ident)
                if manifest.get('origin') != 'scheduled' or manifest['grafana_sqlite'] != newest['grafana_sqlite']:
                    continue
                if manifest['created'] > newest['created']:
                    continue
                valid.append(ident)
            except (OSError, ValueError, TypeError, KeyError):
                skipped += 1
        removed = 0
        for ident in valid[max(0, keep-1):]:
            shutil.rmtree(self._directory(ident))
            removed += 1
        return {'pruned': removed, 'retention_skipped': skipped}

    def restore_modules(self, ident, stage):
        directory=self._directory(ident)
        stage('Sicherung prüfen')
        manifest=self._verify(directory,ident)
        name='manager/adaptive-v4.json'
        if name not in manifest['files']:
            raise ValueError('Keine Modulkonfiguration enthalten')
        state=json.loads((directory/name).read_text(encoding='utf-8'))
        modes=state['modes']; enabled=state['enabled']
        if type(enabled) is not bool or not isinstance(modes,dict) or any(k not in v4.FIELDS or v not in ('auto','on','off') for k,v in modes.items()):
            raise ValueError('Ungültige Modulkonfiguration')
        stage('Aktuellen Zustand sichern')
        saved=self.create(stage, origin="restore")
        stage('Moduleinstellungen wiederherstellen')
        adaptive=self.manager.adaptive
        with adaptive.lock:
            if adaptive.invalid:
                raise ValueError('Registry beschädigt')
            # Keep current inventory and health; reset fingerprint for next scan.
            updated={**adaptive.state,'enabled':enabled,'modes':modes,'fingerprint':''}
            atomic_json(adaptive.path,updated)
            adaptive.state=updated
        return {'backup_id':ident,'rollback_backup_id':saved['backup_id'],'enabled':enabled}
