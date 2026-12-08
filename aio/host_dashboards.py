"""Opt-in per-host publishing. No deletion, no overwrite of unmanaged dashboards."""
import hashlib
import http.client
import json
import threading
from .adaptive import atomic_json, publish
from .discovery import scope
from .dashboards import host

MAX_DASHBOARDS = 16


class HostDashboards:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.invalid = False
        self.entries = {}
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or len(data)>MAX_DASHBOARDS:
                raise ValueError('Ungültige Registry')
            for ident, entry in data.items():
                if (not isinstance(entry,dict) or set(entry) not in ({'scope','host','enabled','fingerprint','error'}, {'scope','host','enabled','fingerprint','error','modes'})
                    or not isinstance(entry['scope'],list) or len(entry['scope'])!=2 or not all(isinstance(s,str) for s in entry['scope'])
                    or not isinstance(entry['host'],str) or not host.HOSTNAME.fullmatch(entry['host'])
                    or ident != host.uid(entry['scope'],entry['host']) or type(entry['enabled']) is not bool
                    or not isinstance(entry['fingerprint'],str) or not isinstance(entry['error'],str)):
                    raise ValueError('Ungültige Registry')
                entry['modes'] = host.validate_modes(entry.get('modes',{}))
            self.entries=data
        except FileNotFoundError:
            pass
        except (OSError,ValueError,TypeError):
            self.invalid=True

    def _save(self, entries):
        atomic_json(self.path, entries)
        self.entries=entries

    def snapshot(self, config):
        with self.lock:
            return {'invalid':self.invalid, 'limit':MAX_DASHBOARDS,
                    'entries': {v['host']:dict(uid=k,enabled=v['enabled'],published=bool(v['fingerprint']),error=v['error'],modes=dict(v.get('modes',{})))
                                for k,v in self.entries.items() if v['scope']==scope(config)}}

    def configure(self, config, inventory, name, enabled):
        with self.lock:
            if self.invalid or not config.get('configured') or type(enabled) is not bool or not isinstance(name,str) or not host.HOSTNAME.fullmatch(name):
                raise ValueError('Host-Dashboard-Konfiguration ungültig oder Registry beschädigt')
            ident=host.uid(scope(config),name)
            if enabled:
                if inventory['status']!='ok' or not any(h['host']==name for h in inventory['hosts']):
                    raise ValueError('Zuerst eine erfolgreiche Geräteerkennung durchführen')
                if ident not in self.entries and len(self.entries)>=MAX_DASHBOARDS:
                    raise ValueError('Dashboard-Grenze erreicht')
                # Validate bucket and layout before saving subscription.
                host.dashboard(scope(config), next(h for h in inventory['hosts'] if h['host']==name))
            elif ident not in self.entries:
                raise ValueError('Dashboard nicht verwaltet')
            entry=self.entries.get(ident,dict(scope=scope(config),host=name,fingerprint='',error='',modes={}))
            self._save({**self.entries,ident:{**entry,'enabled':enabled}})
            return ident

    def configure_modes(self, config, name, modes, expected_uid):
        with self.lock:
            if self.invalid or not config.get('configured') or not isinstance(name,str) or not host.HOSTNAME.fullmatch(name):
                raise ValueError('Ungültiger Host oder Registry')
            ident = host.uid(scope(config), name)
            if ident != expected_uid or ident not in self.entries:
                raise ValueError('Host-Dashboard nicht verwaltet oder Organisation/Bucket geändert')
            modes = host.validate_modes(modes)
            self._save({**self.entries, ident:{**self.entries[ident], 'modes':modes}})
            return self.snapshot(config)

    def sync(self,config,inventory,*,only=None,force=False):
        with self.lock:
            if self.invalid or not config.get('configured') or inventory['status'] not in ('ok','unknown'):
                return
            hosts={h['host']:h for h in inventory['hosts']}
            for ident,entry in list(self.entries.items()):
                if (not entry['enabled'] or entry['scope']!=scope(config) or entry['host'] not in hosts or (only and ident!=only)):
                    continue
                try:
                    data=host.dashboard(entry['scope'],hosts[entry['host']],entry.get('modes',{}))
                    digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
                    if not force and digest==entry['fingerprint'] and not entry['error']:
                        continue
                    publish(config,data,uid=ident,managed_tag=host.MANAGED,identity_tag=ident)
                    updated={**entry,'fingerprint':digest,'error':''}
                except (OSError,ValueError,KeyError,TypeError,http.client.HTTPException) as exc:
                    updated={**entry,'error':'Veröffentlichung nicht bestätigt: '+type(exc).__name__}
                self._save({**self.entries,ident:updated})
