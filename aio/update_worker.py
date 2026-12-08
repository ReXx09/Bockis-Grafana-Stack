"""Independent image preparation worker. Never stop, rename or delete containers.

The report is an update preflight, not a backup or permission to replace a service.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from .adaptive import atomic_json
from .docker_api import DockerClient, DockerApiError
from .jobs import now
from .services import SERVICE_DEFINITIONS


def prepare(docker, service, directory):
    if service not in SERVICE_DEFINITIONS:
        raise ValueError('Unbekannter Dienst')
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink():
        raise ValueError('Ungültiges Update-Verzeichnis')
    directory.chmod(0o700)
    path = directory/(service+'.json')
    # Invalidate any previous ready report before starting a new attempt.
    atomic_json(path, {'service':service,'status':'preparing','checked_at':now()})
    try:
        name = 'bocki-aio-'+service
        image = SERVICE_DEFINITIONS[service]['image']
        old = docker.inspect(name)
        container_id, old_id = old.get('Id'), old.get('Image')
        if not container_id or not old_id:
            raise DockerApiError('Kein eindeutiger Ausgangscontainer')
        docker.pull(image)
        new_id = docker.image_id(image)
        if not new_id:
            raise DockerApiError('Neues Image nicht nachweisbar')
        current = docker.inspect(name)
        if current.get('Id') != container_id or current.get('Image') != old_id:
            raise DockerApiError('Ausgangscontainer wurde geändert')
        old_available = docker.image_id(old_id) == old_id
        report = dict(service=service, action='update', status='image-pulled', checked_at=now(),
                      image=image, container_id=container_id, previous_image_id=old_id,
                      candidate_image_id=new_id, update_available=old_id != new_id,
                      previous_image_available=old_available, replacement_allowed=False)
        atomic_json(path, report)
        return report
    except Exception:
        atomic_json(path, {'service':service,'status':'failed','checked_at':now()})
        raise


def run_worker(docker, service, directory):
    # Injected Docker adapters use exactly the same worker logic during tests.
    if type(docker) is not DockerClient:
        return prepare(docker, service, directory)
    if service not in SERVICE_DEFINITIONS:
        raise ValueError('Unbekannter Dienst')
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink():
        raise ValueError('Ungültiges Update-Verzeichnis')
    directory.chmod(0o700)
    path = directory/(service+'.json')
    atomic_json(path, {'service':service,'status':'preparing','checked_at':now()})
    try:
        result = subprocess.run([sys.executable,'-m','aio.update_worker','--service',service,
                                 '--directory',str(directory),'--socket',docker.socket_path],
                                capture_output=True, timeout=1800, check=True, text=True)
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, ValueError, OSError):
        atomic_json(path, {'service':service,'status':'failed','checked_at':now()})
        raise DockerApiError('Update-Vorbereitung fehlgeschlagen oder unterbrochen') from None


def reports(directory):
    output = []
    for service in SERVICE_DEFINITIONS:
        path = directory/(service+'.json')
        if path.is_file() and not path.is_symlink():
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                if data['service'] != service or data['status'] not in ('preparing','failed','image-pulled'):
                    raise ValueError('invalid report')
                fields = ('service','status','checked_at','image','container_id','previous_image_id',
                          'candidate_image_id','update_available','previous_image_available','replacement_allowed')
                output.append({k:data[k] for k in fields if k in data})
            except (ValueError, KeyError, OSError, TypeError):
                output.append({'service':service,'status':'failed'})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--service', choices=SERVICE_DEFINITIONS, required=True)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--socket', default='/var/run/docker.sock')
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(DockerClient(args.socket), args.service, args.directory)))
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
