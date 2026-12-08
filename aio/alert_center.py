"""Read-only Grafana 11 rule status summary, without query or contact details."""
import http.client
import time
from .dashboard_catalog import _api

PATH = "/prometheus/grafana/api/v1/rules?limit_alerts=0"

def summarize(response):
    if not isinstance(response,dict) or response.get("status")!="success":
        raise ValueError("Regelstatus nicht bestätigt")
    data=response.get("data")
    if not isinstance(data,dict) or not isinstance(data.get("groups"),list):
        raise ValueError("Regelgruppen fehlen")
    if data.get("nextToken") or response.get("nextToken"):
        raise ValueError("Unvollständige Regelabfrage")
    counts={k:0 for k in ("rules","firing","pending","error","no_data","inactive","unknown")}
    for group in data["groups"]:
        if not isinstance(group,dict) or not isinstance(group.get("rules"),list):
            raise ValueError("Regelgruppe ungültig")
        for rule in group["rules"]:
            if not isinstance(rule,dict):
                raise ValueError("Regel ungültig")
            if rule.get("type")=="recording":
                continue
            if rule.get("type")!="alerting":
                raise ValueError("Regeltyp unbekannt")
            counts["rules"]+=1
            state=rule.get("state")
            health=rule.get("health")
            totals=rule.get("totals",{})
            if not isinstance(totals,dict) or any(type(v) is not int or v<0 for v in totals.values()):
                raise ValueError("Instanzsummen ungültig")
            # A rule may contain several instance states. Counts overlap deliberately.
            firing=state=="firing" or totals.get("alerting",0)>0
            pending=state=="pending" or totals.get("pending",0)>0
            error=health=="error" or totals.get("error",0)>0
            no_data=health=="nodata" or totals.get("nodata",0)>0
            counts["firing"]+=int(firing)
            counts["pending"]+=int(pending)
            counts["error"]+=int(error)
            counts["no_data"]+=int(no_data)
            if not any((firing,pending,error,no_data)):
                # Inactive is not proof of health (including paused/unevaluated rules).
                if state=="inactive" and health=="ok" and totals.get("normal",0)>0 and not any(v for k,v in totals.items() if k!="normal"):
                    counts["inactive"]+=1
                else:
                    counts["unknown"]+=1
    return counts

def live(config):
    result={"checked_at":int(time.time()),"status":"unknown","counts":None}
    if not config.get("configured"):
        return result
    try:
        _, data=_api(config,PATH)
        result["counts"]=summarize(data)
        result["status"]="observed"
    except (OSError,ValueError,TypeError,KeyError,http.client.HTTPException):
        pass
    return result
