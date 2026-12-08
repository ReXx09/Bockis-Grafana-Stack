"""Explicit organization home preference, with optimistic check and local backup."""
import secrets
from .dashboard_catalog import _api, _get
from .adaptive import atomic_json
from .dashboards import v4

def status(config):
    _, prefs = _api(config, "/org/preferences")
    if not isinstance(prefs, dict):
        raise ValueError("Grafana Einstellungen nicht prüfbar")
    uid = prefs.get("homeDashboardUID", "")
    if not isinstance(uid, str):
        raise ValueError("Grafana Startseite nicht prüfbar")
    # A legacy numeric home ID without a UID is not safe to replace blindly.
    if not uid and prefs.get("homeDashboardId", 0):
        raise ValueError("Alte Startseiten-ID muss manuell geprüft werden")
    return {"uid": uid, "is_homelab": uid == v4.UID}

def set_home(config, data_dir, payload):
    if (set(payload) != {"confirm","expected_uid"} or payload["confirm"] is not True
            or not isinstance(payload["expected_uid"],str)):
        raise ValueError("Startseitenänderung bestätigen")
    obj = _get(config, v4.UID)
    if v4.MANAGED_TAG not in obj["dashboard"].get("tags",[]) or obj.get("meta",{}).get("provisioned") is not False:
        raise ValueError("Verwaltete Hauptübersicht fehlt oder UID ist geschützt")
    current = status(config)
    if current["uid"] != payload["expected_uid"]:
        raise ValueError("Startseite inzwischen geändert; neu laden")
    if current["is_homelab"]:
        return current
    directory = data_dir / "dashboard-home"
    if directory.is_symlink():
        raise ValueError("Sicherungspfad ungültig")
    directory.mkdir(mode=0o700,exist_ok=True)
    directory.chmod(0o700)
    name = "home-" + secrets.token_hex(8) + ".json"
    atomic_json(directory / name, current)
    # PATCH only this preference; do not overwrite theme, timezone or locale.
    _api(config, "/org/preferences", method="PATCH", body={"homeDashboardUID":v4.UID})
    updated = status(config)
    if not updated["is_homelab"]:
        raise ValueError("Startseitenänderung nicht bestätigt")
    return {**updated,"backup":name}
