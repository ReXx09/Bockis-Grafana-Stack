"""CI-only Docker replacement/rollback rehearsal; never imported by the manager.

Uses disposable Alpine containers without mounts, ports or production network.
"""
import time
import secrets
from aio.docker_api import DockerClient

def run():
    d=DockerClient()
    d.pull("alpine:3.21")
    d.pull("alpine:3.22")
    old=d.image_id("alpine:3.21")
    new=d.image_id("alpine:3.22")
    assert old!=new
    name="bocki-ci-rehearsal-"+secrets.token_hex(8)
    held=name+"-previous"
    old_id=None
    candidate_id=None
    def ready(ident):
        for _ in range(20):
            state=d.inspect(ident)["State"]
            if state["Running"]:
                return True
            if state.get("Status")=="exited":
                return False
            time.sleep(.25)
        return False
    def spec(image,cmd):
        return {"Image":image,"Cmd":cmd,"StopTimeout":2,"HostConfig":{"NetworkMode":"none","RestartPolicy":{"Name":"no"}}}
    try:
        d.create_container(name,spec(old,["sleep","300"]))
        old_id=d.inspect(name)["Id"]
        d.start(old_id)
        assert ready(old_id)
        # Rehearse a failing candidate, then return to the exact original ID.
        d.action(old_id,"stop")
        d.rename(old_id,held)
        d.create_container(name,spec(new,["sh","-c","exit 42"]))
        candidate_id=d.inspect(name)["Id"]
        d.start(candidate_id)
        for _ in range(40):
            if d.inspect(candidate_id)["State"]["Status"]=="exited":break
            time.sleep(.25)
        else:raise AssertionError("Candidate did not exit")
        assert d.inspect(candidate_id)["State"]["ExitCode"]==42
        d.remove(candidate_id)
        candidate_id=None
        d.rename(old_id,name)
        d.start(old_id)
        assert ready(old_id)
        assert d.inspect(name)["Id"]==old_id and d.inspect(name)["Image"]==old
        # Rehearse successful replacement, retain stopped original until verification.
        d.action(old_id,"stop")
        d.rename(old_id,held)
        d.create_container(name,spec(new,["sleep","300"]))
        candidate_id=d.inspect(name)["Id"]
        d.start(candidate_id)
        assert ready(candidate_id)
        assert d.inspect(name)["Image"]==new
        assert d.inspect(old_id)["State"]["Running"] is False
        print("Isolated replacement and original-container rollback verified")
    finally:
        for ident in (candidate_id,old_id):
            if ident:d.remove(ident)

if __name__=="__main__":
    run()
