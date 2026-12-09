"""Minimal Docker Engine API client over the mounted Unix socket."""

from __future__ import annotations

import json
import socket
from urllib.parse import quote


class DockerApiError(RuntimeError):
    pass


class DockerClient:
    def __init__(self, socket_path: str = "/var/run/docker.sock") -> None:
        self.socket_path = socket_path

    def request(self, method: str, path: str, payload: dict | None = None) -> object:
        _, body = self._transact(method, path, payload)
        if not body:
            return {}
        try:
            return json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def _transact(self, method: str, path: str, payload: dict | None = None) -> tuple[dict, bytes]:
        body = json.dumps(payload).encode() if payload is not None else b""
        request = (
            f"{method} {path} HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
        ).encode() + body
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            # Stop/restart may wait for Docker's graceful stop period.
            # Do not race the default 10-second Linux stop timeout.
            lifecycle = method == "POST" and path.endswith(("/stop", "/restart"))
            connection.settimeout(60 if lifecycle else 10)
            connection.connect(self.socket_path)
            connection.sendall(request)
            response = b""
            while True:
                chunk = connection.recv(65536)
                if not chunk:
                    break
                response += chunk
        finally:
            connection.close()
        headers, _, body = response.partition(b"\r\n\r\n")
        status_line = headers.splitlines()[0].decode("ascii", errors="replace")
        status = int(status_line.split()[1])
        if status >= 400:
            raise DockerApiError(body.decode("utf-8", errors="replace") or status_line)
        header_map = {
            line.split(b":", 1)[0].strip().lower(): line.split(b":", 1)[1].strip().lower()
            for line in headers.splitlines()[1:]
            if b":" in line
        }
        if header_map.get(b"transfer-encoding") == b"chunked":
            body = self._decode_chunked(body)
        return header_map, body

    @staticmethod
    def _decode_chunked(body: bytes) -> bytes:
        decoded = bytearray()
        position = 0
        while True:
            line_end = body.find(b"\r\n", position)
            if line_end < 0:
                raise DockerApiError("Ungueltige chunked Docker-Antwort")
            size_text = body[position:line_end].split(b";", 1)[0].strip()
            try:
                size = int(size_text, 16)
            except ValueError as error:
                raise DockerApiError("Ungueltige chunked Docker-Antwort") from error
            position = line_end + 2
            if size == 0:
                return bytes(decoded)
            end = position + size
            if end + 2 > len(body) or body[end:end + 2] != b"\r\n":
                raise DockerApiError("Ungueltige chunked Docker-Antwort")
            decoded.extend(body[position:end])
            position = end + 2

    def containers(self) -> list[dict[str, object]]:
        result = self.request("GET", "/containers/json?all=1")
        return result if isinstance(result, list) else []

    def inspect(self, name: str) -> dict[str, object]:
        result = self.request("GET", f"/containers/{quote(name, safe='')}/json")
        return result if isinstance(result, dict) else {}

    def container_exists(self, name: str) -> bool:
        try:
            self.request("GET", f"/containers/{quote(name, safe='')}/json")
            return True
        except DockerApiError:
            return False

    def ensure_network(self, name: str) -> None:
        try:
            self.request("GET", f"/networks/{quote(name, safe='')}")
        except DockerApiError:
            self.request("POST", "/networks/create", {"Name": name, "Driver": "bridge"})

    def connect_network(self, network: str, container: str) -> None:
        try:
            self.request(
                "POST",
                f"/networks/{quote(network, safe='')}/connect",
                {"Container": container},
            )
        except DockerApiError as error:
            if "already exists" not in str(error).lower():
                raise

    def create_container(self, name: str, spec: dict) -> None:
        self.request("POST", f"/containers/create?name={quote(name, safe='')}", spec)

    def start(self, name: str) -> None:
        self.action(name, "start")

    def remove(self, name: str) -> None:
        safe_name = quote(name, safe="")
        self.request("DELETE", f"/containers/{safe_name}?force=1")

    def rename(self, name: str, new_name: str) -> None:
        self.request("POST", f"/containers/{quote(name, safe='')}/rename?name={quote(new_name, safe='')}")

    def action(self, container_name: str, action: str) -> None:
        safe_name = quote(container_name, safe="")
        endpoint = {"start": "start", "stop": "stop", "restart": "restart"}[action]
        self.request("POST", f"/containers/{safe_name}/{endpoint}")

    def pull(self, image: str) -> None:
        repository, _, tag = image.partition(":")
        query = f"?fromImage={quote(repository, safe='')}"
        if tag:
            query += f"&tag={quote(tag, safe='')}"
        _, body = self._transact("POST", f"/images/create{query}")
        # Docker reports registry errors in JSON progress messages even with HTTP 200.
        for line in body.splitlines():
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except (ValueError, UnicodeError) as exc:
                raise DockerApiError("Ungültiger Image-Download-Status") from exc
            if not isinstance(message, dict) or message.get("error") or message.get("errorDetail"):
                raise DockerApiError("Image-Download fehlgeschlagen")

    def image_id(self, image: str) -> str:
        result = self.request("GET", f"/images/{quote(image, safe='')}/json")
        return str(result.get("Id", "")) if isinstance(result, dict) else ""

    def logs(self, name: str, tail: int = 200) -> str:
        path = f"/containers/{quote(name, safe='')}/logs?stdout=1&stderr=1&tail={int(tail)}"
        _, body = self._transact("GET", path)
        return self._demux_logs(body)

    def exec_run(self, name: str, cmd: list[str]) -> str:
        created = self.request("POST", f"/containers/{quote(name, safe='')}/exec", {"Cmd": cmd, "AttachStdout": True, "AttachStderr": True})
        exec_id = created.get("Id", "") if isinstance(created, dict) else ""
        if not exec_id:
            raise DockerApiError("Exec-Instanz konnte nicht erstellt werden")
        _, body = self._transact("POST", f"/exec/{quote(exec_id, safe='')}/start", {"Detach": False, "Tty": False})
        return self._demux_logs(body)

    @staticmethod
    def _demux_logs(raw: bytes) -> str:
        if not raw:
            return ""
        lines = []
        position = 0
        while position + 8 <= len(raw):
            stream_type = raw[position]
            if stream_type not in (0, 1, 2) or raw[position + 1:position + 4] != b"\x00\x00\x00":
                return raw.decode("utf-8", errors="replace")
            size = int.from_bytes(raw[position + 4:position + 8], "big")
            position += 8
            if position + size > len(raw):
                break
            lines.append(raw[position:position + size].decode("utf-8", errors="replace"))
            position += size
        return "".join(lines) if lines else raw.decode("utf-8", errors="replace")
