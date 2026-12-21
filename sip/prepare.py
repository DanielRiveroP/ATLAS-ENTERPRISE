"""Run explicitly as root on a NEW, dedicated Ubuntu 24.04 VM, never on a workstation."""
import getpass
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atlas.sip import validate


def profile(caller, password, public_ip):
    from atlas.sip import user
    user(caller)
    if not re.fullmatch(r"[a-zA-Z0-9._!@%+=-]{8,128}", password):
        raise ValueError("Usa una contraseña SIP larga sin espacios ni separadores de configuración.")
    address = ipaddress.IPv4Address(public_ip)
    if not address.is_global:
        raise ValueError("Usa la IPv4 pública de la instancia.")
    return rf"""[atlas-tls]
type=transport
protocol=tls
bind=0.0.0.0:5061
method=tlsv1_2
ca_list_file=/etc/ssl/certs/ca-certificates.crt
verify_server=yes
local_net=10.0.0.0/8
local_net=172.16.0.0/12
local_net=192.168.0.0/16
external_signaling_address={address}
external_media_address={address}

[atlas-login]
type=auth
auth_type=userpass
username={caller}
password={password}

[atlas-reg]
type=registration
transport=atlas-tls
outbound_auth=atlas-login
server_uri=sip:sip.linphone.org:5061\;transport=tls
client_uri=sip:{caller}@sip.linphone.org
contact_user={caller}
line=yes
endpoint=atlas
retry_interval=180
max_retries=3
expiration=600

[atlas]
type=endpoint
transport=atlas-tls
outbound_auth=atlas-login
outbound_proxy=sip:sip.linphone.org:5061\;transport=tls\;lr
from_user={caller}
from_domain=sip.linphone.org
context=atlas-owner
disallow=all
allow=alaw,ulaw
direct_media=no
rtp_symmetric=yes
force_rport=yes
rewrite_contact=yes
allow_transfer=no
media_encryption=sdes
media_encryption_optimistic=no
"""


def dialplan(config):
    from atlas.sip import user
    caller, owner = user(config["caller"]), user(config["owner"])
    owner = owner.replace(".", "[.]")
    return """[general]
static=yes
[atlas-owner]
exten => @CALLER,1,Set(REMOTE=${CHANNEL(pjsip,remote_uri)})
 same => n,GotoIf($[${REGEX("^@OWNER$" ${PJSIP_PARSE_URI(${REMOTE},user)})} = 1]?domain:deny)
 same => n(domain),GotoIf($[${REGEX("^sip[.]linphone[.]org$" ${PJSIP_PARSE_URI(${REMOTE},host)})} = 1]?allowed:deny)
 same => n(allowed),Answer()
 same => n,AudioSocket(@ID,127.0.0.1:19093)
 same => n(deny),Hangup()
""".replace("@CALLER", caller).replace("@OWNER", owner).replace("@ID", config["incoming_id"])


INCOMING = """[Unit]
Description=ATLAS private incoming audio
After=network-online.target asterisk.service
Requires=asterisk.service
[Service]
User=asterisk
Group=asterisk
WorkingDirectory=/opt/atlas
ExecStart=/opt/atlas/venv/bin/python -m atlas.sip receive
Restart=on-failure
RestartSec=15
PrivateTmp=true
NoNewPrivileges=true
ProtectHome=true
ProtectSystem=strict
[Install]
WantedBy=multi-user.target
"""

SERVICE = """[Unit]
Description=ATLAS private Linphone call
After=network-online.target asterisk.service
Requires=asterisk.service
[Service]
Type=oneshot
User=asterisk
Group=asterisk
WorkingDirectory=/opt/atlas
ExecStart=/opt/atlas/venv/bin/python -m atlas.sip poll
TimeoutStartSec=infinity
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/var/lib/atlas-sip /var/spool/asterisk
"""
TIMER = """[Unit]
Description=Check for a new Radar25 batch
[Timer]
OnCalendar=*-*-* *:00/15:00
AccuracySec=1s
Persistent=false
[Install]
WantedBy=timers.target
"""

FIREWALL = """[Unit]
Description=ATLAS SRTP on the dedicated instance
After=network-online.target netfilter-persistent.service
[Service]
Type=oneshot
ExecStart=/bin/sh -ec '/usr/sbin/iptables -C INPUT -p udp --dport 10000:10009 -j ACCEPT || /usr/sbin/iptables -I INPUT 1 -p udp --dport 10000:10009 -j ACCEPT'
RemainAfterExit=true
[Install]
WantedBy=multi-user.target
"""


def run(*args):
    subprocess.run(args, check=True)


def save(path, text, private=False):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("Ruta no válida.")
    path.write_text(text, encoding="utf-8")
    if private:
        shutil.chown(path, user="root", group="asterisk")
        path.chmod(0o640)
    else:
        path.chmod(0o644)


def main():
    if sys.platform != "linux" or os.getuid() != 0:
        raise SystemExit("Solo para la VM Ubuntu dedicada. Ejecuta con sudo.")
    info = platform.freedesktop_os_release()
    if info.get("ID") != "ubuntu" or info.get("VERSION_ID") != "24.04":
        raise SystemExit("Se requiere Ubuntu Server 24.04.")
    if any(Path(p).exists() for p in ("/etc/asterisk", "/opt/atlas", "/etc/atlas-sip.json",
                                      "/var/lib/atlas-sip", "/etc/systemd/system/atlas-sip.timer")):
        raise SystemExit("Se detectó una instalación. No se sobrescribirá. Revisa SIP.md.")
    if sys.argv[1:] == ["--stdin"]:
        data = json.loads(sys.stdin.readline())
        config = validate(data["config"])
        secret, ip = data["password"], data["ip"]
    else:
        if input("Solo VM nueva. Instalar Asterisk y Piper sin activar llamadas. Escribe INSTALAR > ") != "INSTALAR":
            return
        config = validate({"host": input("URL de tu Worker > ").strip().removeprefix("https://").rstrip("/"),
                           "key": getpass.getpass("ATLAS_KEY > ").strip(),
                           "owner": input("Usuario Linphone del iPhone, sin dominio > ").strip(),
                           "caller": input("Usuario Linphone de ATLAS, sin dominio > ").strip()})
        secret = getpass.getpass("Contraseña SIP de ATLAS > ")
        ip = input("IPv4 pública de la VM > ").strip()
    config["incoming_id"] = str(uuid4())
    profile_text = profile(config["caller"], secret, ip)
    os.umask(0o022)
    run("apt-get", "update")
    run("apt-get", "install", "-y", "python3-venv", "ca-certificates", "asterisk", "asterisk-modules", "iptables")
    run("systemctl", "stop", "asterisk")
    for module in ["app_audiosocket", "res_audiosocket", "res_srtp", "chan_pjsip", "pbx_spool"]:
        if not list(Path("/usr/lib").glob("**/asterisk/modules/" + module + ".so")):
            raise SystemExit("Falta el módulo " + module + ". No se ha habilitado el piloto.")
    base = Path("/opt/atlas")
    base.mkdir()
    shutil.copytree(ROOT / "atlas", base / "atlas", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (base / "atlas").chmod(0o755)
    for module in (base / "atlas").glob("*.py"):
        module.chmod(0o644)
    for directory in ("/var/lib/atlas-sip", "/var/spool/asterisk/tmp", "/var/spool/asterisk/outgoing"):
        Path(directory).mkdir(exist_ok=True, mode=0o750)
        shutil.chown(directory, user="asterisk", group="asterisk")
    save("/etc/atlas-sip.json", json.dumps(config), True)
    conf = Path("/etc/asterisk")
    shutil.copytree(conf, "/opt/atlas/vendor-defaults")
    (base / "vendor-defaults").chmod(0o700)
    save(conf / "pjsip.conf", profile_text, True)
    save(conf / "rtp.conf", "[general]\nrtpstart=10000\nrtpend=10009\nstrictrtp=yes\n")
    save(conf / "extensions.conf", dialplan(config), True)
    save(conf / "http.conf", "[general]\nenabled=no\n")
    save(conf / "manager.conf", "[general]\nenabled=no\n")
    save(conf / "modules.conf", "[modules]\nautoload=yes\nnoload=chan_iax2.so\nnoload=chan_sip.so\n"
         "noload=chan_unistim.so\nnoload=chan_mgcp.so\nnoload=chan_skinny.so\nnoload=chan_ooh323.so\n")
    save("/etc/systemd/system/atlas-sip.service", SERVICE)
    save("/etc/systemd/system/atlas-incoming.service", INCOMING)
    save("/etc/systemd/system/atlas-sip.timer", TIMER)
    if sys.argv[1:] == ["--stdin"]:
        save("/etc/systemd/system/atlas-rtp.service", FIREWALL)
    run("systemctl", "daemon-reload")
    if sys.argv[1:] == ["--stdin"]:
        run("systemctl", "enable", "--now", "atlas-rtp.service")
    run("python3", "-m", "venv", "/opt/atlas/venv")
    py = "/opt/atlas/venv/bin/python"
    run(py, "-m", "pip", "install", "--only-binary=:all:", "piper-tts==1.9.2")
    run(py, "-m", "piper_tts.download_voices", "--download-dir", "/opt/atlas/voice", "es_ES-davefx-medium")
    run("systemctl", "enable", "--now", "asterisk")
    run("systemctl", "enable", "--now", "atlas-incoming.service")
    print("Recepción configurada. Las llamadas salientes automáticas siguen apagadas.")


if __name__ == "__main__":
    main()
