"""Production setup: protected media, HTTPS behind a proxy, gunicorn with WhiteNoise."""

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from django.urls import reverse

from gwiriek.equipment.models import Attachment, Item

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def attachment(harness_model, make_item, months_ago):
    item = make_item(harness_model, label="H-1", manufactured_on=months_ago(12))
    return Attachment.objects.create(
        item=Item.objects.get(pk=item.id), file=ContentFile(b"invoice", name="facture.pdf")
    )


def test_media_are_served_to_staff_only(admin_client, client, attachment):
    url = attachment.file.url
    assert url.startswith("/media/items/")

    response = client.get(url)
    assert response.status_code == 302
    assert reverse("admin:login") in response["Location"]

    response = admin_client.get(url)
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == b"invoice"

    assert admin_client.get("/media/items/../../pyproject.toml").status_code in (400, 404)
    assert admin_client.get("/media/nothing.pdf").status_code == 404


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GWIRIEK_")}
    env.update(
        DJANGO_SETTINGS_MODULE="gwiriek.settings",
        GWIRIEK_SECRET_KEY="test-" + "x" * 60,
        GWIRIEK_EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
    )
    env.update(extra)
    return env


def _check_deploy(level: str = "WARNING", **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy", "--fail-level", level],
        cwd=ROOT,
        env=_env(**extra),
        capture_output=True,
        text=True,
    )


def test_check_deploy_passes_behind_an_https_proxy():
    # HSTS left to the proxy: the only remaining warning is silenced explicitly.
    result = _check_deploy(GWIRIEK_HTTPS="true", GWIRIEK_SILENCED_SYSTEM_CHECKS="security.W004")
    assert result.returncode == 0, result.stdout + result.stderr

    result = _check_deploy("ERROR", GWIRIEK_HTTPS="true", GWIRIEK_HSTS_SECONDS="3600")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "security.W004" not in result.stderr


def test_check_deploy_needs_a_real_mail_backend_or_a_silenced_check():
    console = "django.core.mail.backends.console.EmailBackend"
    result = _check_deploy("ERROR", GWIRIEK_HTTPS="true", GWIRIEK_EMAIL_BACKEND=console)
    assert "mail.E001" in result.stderr
    result = _check_deploy(
        "ERROR",
        GWIRIEK_HTTPS="true",
        GWIRIEK_EMAIL_BACKEND=console,
        GWIRIEK_SILENCED_SYSTEM_CHECKS="mail.E001",
    )
    assert result.returncode == 0, result.stderr


def test_check_deploy_warns_without_https():
    result = _check_deploy(GWIRIEK_HSTS_SECONDS="3600")
    output = result.stdout + result.stderr
    assert result.returncode != 0
    for check in ("security.W008", "security.W012", "security.W016"):
        assert check in output


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _get(url: str, **headers: str) -> tuple[int, bytes, dict[str, str]]:
    request = urllib.request.Request(url, headers=headers)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(request, timeout=5) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def test_gunicorn_serves_the_admin_and_static_files(tmp_path):
    """Run the production stack: migrate, collectstatic, then gunicorn behind a "proxy"."""
    env = _env(
        GWIRIEK_DATABASE_URL=f"sqlite:///{tmp_path / 'prod.sqlite3'}",
        GWIRIEK_STATIC_ROOT=str(tmp_path / "static"),
        GWIRIEK_MEDIA_ROOT=str(tmp_path / "media"),
        GWIRIEK_ALLOWED_HOSTS="epi.example.org",
        GWIRIEK_HTTPS="true",
    )
    for args in (["migrate", "-v0"], ["collectstatic", "--noinput", "-v0"]):
        subprocess.run(
            [sys.executable, "-m", "gwiriek.cli", "manage", *args],
            cwd=tmp_path,
            env=env,
            check=True,
            capture_output=True,
        )
    port = _free_port()
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "gunicorn",
            "gwiriek.wsgi:application",
            "--bind",
            f"127.0.0.1:{port}",
            "--workers",
            "1",
        ],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    base = f"http://127.0.0.1:{port}"
    proxy = {"Host": "epi.example.org", "X-Forwarded-Proto": "https"}
    try:
        for _attempt in range(100):
            try:
                status, _body, _headers = _get(f"{base}/login/", **proxy)
                break
            except OSError:
                time.sleep(0.1)
        else:  # pragma: no cover - only when gunicorn does not start
            server.kill()
            pytest.fail(server.stderr.read().decode() if server.stderr else "no gunicorn")
        assert status == 200

        status, body, _headers = _get(f"{base}/static/admin/css/base.css", **proxy)
        assert status == 200
        assert b"body" in body

        status, _body, headers = _get(f"{base}/login/", Host="epi.example.org")
        assert status == 301  # plain HTTP is redirected to HTTPS
        assert headers["Location"].startswith("https://epi.example.org/")

        status, _body, _headers = _get(f"{base}/login/", Host="evil.example.org")
        assert status == 400  # host not allowed
    finally:
        server.terminate()
        server.wait(timeout=10)
