"""Interactive one-file installer for Oracle Cloud Shell. No local dependencies."""
import getpass
import configparser
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time
import zipfile

ROOT = Path.home() / ".atlas-casa"
SHAPE = "VM.Standard.A1.Flex"
CIDR = "10.177.0.0/16"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def confirm(message):
    code = secrets.token_hex(2).upper()
    started = time.monotonic()
    value = input(message + "\nEscribe " + code + " para confirmar o Intro para cancelar > ")
    require(value == code and time.monotonic() - started < 120, "Operación cancelada o caducada.")


def asset(name):
    with zipfile.ZipFile(sys.argv[0]) as z:
        return z.read(name)


def run(args, data=None, live=False, timeout=360):
    p = subprocess.run(args, input=data, stdout=None if live else subprocess.PIPE,
                       stderr=None if live else subprocess.PIPE, timeout=timeout)
    if p.returncode:
        # Never echo credential-bearing input, cloud API dumps or request headers.
        error = (p.stderr or b"").decode(errors="replace")
        detail = re.search(r'"(?:code|message)":\s*"([^"]{1,160})"', error)
        if "out of host capacity" in error.lower():
            raise Capacity("Oracle no dispone de capacidad gratuita en este dominio.")
        raise RuntimeError("Falló " + " ".join(args[:4]) + ". " +
                           (detail.group(1) if detail else error[:160]))
    return p.stdout or b""


class Capacity(RuntimeError):
    pass


def oci(command, *args):
    raw = run(["oci", *command.split(), *args, "--output", "json"])
    return json.loads(raw)["data"] if raw.strip() else None


def write(path, content):
    temp = path.with_suffix(".tmp")
    temp.write_text(content, encoding="utf-8")
    temp.replace(path)


def save(state):
    write(ROOT / "state.json", json.dumps(state))


def http(host, method, path, headers=None, raw=None):
    con = http.client.HTTPSConnection(host, timeout=45)
    try:
        con.request(method, path, raw, headers or {})
        with con.getresponse() as r:
            return r.status, r.read(2000000)
    finally:
        con.close()


def source_ip():
    status, raw = http("checkip.amazonaws.com", "GET", "/")
    address = ipaddress.IPv4Address(raw.decode().strip())
    require(status == 200 and address.is_global, "Activa la red pública de Oracle Cloud Shell.")
    return str(address)


def rules(source):
    def rule(proto, start, end, network, field):
        return {"source": network, "protocol": proto, "isStateless": False,
                field: {"destinationPortRange": {"min": start, "max": end}}}
    return json.dumps([rule("6", 22, 22, source + "/32", "tcpOptions"),
                       rule("17", 10000, 10009, "0.0.0.0/0", "udpOptions")])


def region():
    if os.environ.get("OCI_CLI_REGION"):
        return os.environ["OCI_CLI_REGION"]
    profile = os.environ.get("OCI_CLI_PROFILE")
    filename = os.environ.get("OCI_CLI_CONFIG_FILE")
    if profile and filename:
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(filename)
        if cfg.has_option(profile, "region"):
            return cfg.get(profile, "region")
    return os.environ.get("OCI_REGION")


def preflight(tenant, state):
    regions = oci("iam region-subscription list", "--tenancy-id", tenant)
    home = next(r["region-name"] for r in regions if r["is-home-region"])
    require(home == region(), "Abre Cloud Shell en la región principal " + home)
    domains = [d["name"] for d in oci("iam availability-domain list", "-c", tenant)]
    current = [i for i in oci("compute instance list", "-c", tenant, "--all")
               if i["lifecycle-state"] != "TERMINATED"]
    if state.get("instance"):
        require(any(i["id"] == state["instance"] and i["shape"] == SHAPE for i in current),
                "No encuentro la VM del piloto. Revisa la consola antes de reintentar.")
        return domains, None
    require(not current, "El instalador solo crea la VM en una cuenta nueva sin otras instancias en la raíz.")
    require(not oci("bv volume list", "-c", tenant, "--all"), "Revisa los volúmenes existentes.")
    for domain in domains:
        volumes = oci("bv boot-volume list", "-c", tenant, "--availability-domain", domain, "--all")
        require(not any(v["lifecycle-state"] != "TERMINATED" for v in volumes),
                "Ya hay discos de arranque. Revisa el consumo antes de crear otra VM.")
    images = oci("compute image list", "-c", tenant, "--operating-system", "Canonical Ubuntu",
                 "--shape", SHAPE, "--all")
    images = [i for i in images if i["display-name"].startswith("Canonical-Ubuntu-24.04-") and
              i["lifecycle-state"] == "AVAILABLE" and not i.get("compartment-id")]
    require(images, "No se encontró una imagen oficial de Ubuntu 24.04 apta para A1.")
    return domains, max(images, key=lambda x: ("minimal" not in x["display-name"].lower(), x["time-created"]))["id"]


def provision(state, source, domains, image):
    tenant, name = state["tenant"], state["name"]
    def create(key, command, *args):
        if not state.get(key):
            print("Oracle ·", key, flush=True)
            data = oci("network " + command + " create", "-c", tenant, "--display-name", name,
                       *args, "--wait-for-state", "AVAILABLE", "--wait-interval-seconds", "4")
            state[key] = data["id"]
            save(state)
        return state[key]

    vcn = create("vcn", "vcn", "--cidr-block", CIDR)
    gateway = create("gateway", "internet-gateway", "--vcn-id", vcn, "--is-enabled", "true")
    route = create("route", "route-table", "--vcn-id", vcn, "--route-rules",
                   json.dumps([{"destination": "0.0.0.0/0", "destinationType": "CIDR_BLOCK",
                                "networkEntityId": gateway}]))
    security = create("security", "security-list", "--vcn-id", vcn, "--ingress-security-rules", rules(source),
                      "--egress-security-rules", '[{"destination":"0.0.0.0/0","protocol":"all"}]')
    if state.get("source") != source:
        oci("network security-list update", "--security-list-id", security,
            "--ingress-security-rules", rules(source), "--force")
        state["source"] = source
        save(state)
    subnet = create("subnet", "subnet", "--vcn-id", vcn, "--cidr-block", "10.177.1.0/24",
                    "--security-list-ids", json.dumps([security]), "--route-table-id", route)
    key = ROOT / "admin"
    if not key.exists():
        require(not state.get("instance"), "Falta la clave de acceso local. No se creará otra VM.")
        run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)])
    boot = ROOT / "boot.sh"
    write(boot, """#!/bin/sh
for port in /dev/console /dev/ttyAMA0 /dev/ttyS0; do
    if test -c "$port"; then
        printf 'ATLAS_HOST %s\\n' "$(cat /etc/ssh/ssh_host_ed25519_key.pub)" > "$port" || true
    fi
done
""")
    if not state.get("instance"):
        for domain in domains:
            try:
                print("Solicitando solo A1 Flex en", domain, flush=True)
                vm = oci("compute instance launch", "-c", tenant, "--availability-domain", domain,
                         "--image-id", image, "--shape", SHAPE, "--display-name", name,
                         "--shape-config", '{"ocpus":1,"memoryInGBs":4}', "--boot-volume-size-in-gbs", "50",
                         "--subnet-id", subnet, "--assign-public-ip", "true",
                         "--ssh-authorized-keys-file", str(key) + ".pub", "--user-data-file", str(boot))
                state["instance"] = vm["id"]
                save(state)
                break
            except Capacity:
                print("Dominio sin capacidad.")
        require(state.get("instance"), "Sin capacidad A1. Repite más tarde. No se ha pedido una VM de pago.")
    vmid = state["instance"]
    for _ in range(40):
        vm = oci("compute instance get", "--instance-id", vmid)
        if vm["lifecycle-state"] == "RUNNING":
            break
        time.sleep(8)
    require(vm["lifecycle-state"] == "RUNNING", "La VM aún no está lista. Repite con este archivo.")
    vnic = oci("compute instance list-vnics", "-c", tenant, "--instance-id", vmid)[0]
    ip = str(ipaddress.IPv4Address(vnic["public-ip"]))
    if not state.get("server_key"):
        print("Verificando la identidad de la VM en la consola de Oracle…", flush=True)
        for _ in range(5):
            time.sleep(20)
            cap = oci("compute console-history capture", "--instance-id", vmid,
                      "--wait-for-state", "SUCCEEDED", "--wait-interval-seconds", "5")
            content = run(["oci", "compute", "console-history", "get-content",
                           "--instance-console-history-id", cap["id"], "--file", "-"])
            match = re.search(rb"ATLAS_HOST (ssh-ed25519 [A-Za-z0-9+/=]+)", content)
            if match:
                state["server_key"] = match.group(1).decode()
                save(state)
                break
        require(state.get("server_key"), "No se verificó la identidad SSH. Repite sin desactivar la comprobación.")
    write(ROOT / "known_hosts", ip + " " + state["server_key"] + "\n")
    return ip


def ssh(ip, command, data=None, live=False):
    return run(["ssh", "-i", str(ROOT / "admin"), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=15", "-o", "StrictHostKeyChecking=yes", "-o", "UserKnownHostsFile=" +
                str(ROOT / "known_hosts"), "ubuntu@" + ip, command], data, live,
               None if command.endswith("atlas.sip test") else 1500)


def multipart(code, kv, secret, tavily=""):
    boundary = "atlas" + secrets.token_hex(18)
    meta = {"main_module": "atlas.mjs", "compatibility_date": "2025-08-01",
            "bindings": [{"name": "RADAR", "type": "kv_namespace", "namespace_id": kv},
                         {"name": "AI", "type": "ai"},
                         {"name": "ATLAS_KEY", "type": "secret_text", "text": secret}]}
    if tavily:
        meta["bindings"].append({"name": "TAVILY_KEY", "type": "secret_text", "text": tavily})
    first = ("--" + boundary + '\r\nContent-Disposition: form-data; name="metadata"\r\n'
             "Content-Type: application/json\r\n\r\n" + json.dumps(meta) +
             "\r\n--" + boundary + '\r\nContent-Disposition: form-data; name="atlas.mjs"; filename="atlas.mjs"'
             "\r\nContent-Type: application/javascript+module\r\n\r\n")
    return "multipart/form-data; boundary=" + boundary, first.encode() + code + ("\r\n--" + boundary + "--\r\n").encode()


class Cloudflare:
    def __init__(self, account, token):
        require(re.fullmatch("[a-f0-9]{32}", account), "ID de cuenta Cloudflare inválido.")
        require(re.fullmatch("[A-Za-z0-9_-]{20,250}", token), "Formato de token inválido.")
        self.base = "/client/v4/accounts/" + account
        self.headers = {"Authorization": "Bearer " + token}

    def api(self, method, path, value=None, mime="application/json", optional=False):
        raw = value if isinstance(value, bytes) else (json.dumps(value).encode() if value is not None else None)
        status, content = http("api.cloudflare.com", method, self.base + path,
                               dict(self.headers, **{"Content-Type": mime}), raw)
        if optional and status == 404:
            return None
        obj = json.loads(content)
        if not (200 <= status < 300 and obj.get("success")):
            codes = [str(x.get("code")) for x in obj.get("errors", [])]
            raise RuntimeError(f"Cloudflare {method} {path}, HTTP {status}, códigos {codes}. Revisa token y permisos.")
        return obj.get("result")

    def check(self):
        self.api("GET", "/storage/kv/namespaces?per_page=1")
        return self.api("GET", "/workers/subdomain", optional=True)

    def deploy(self, state, domain):
        name = state["name"]
        if not domain or not domain.get("subdomain"):
            domain = self.api("PUT", "/workers/subdomain", {"subdomain": name})
        if not state.get("kv"):
            state["kv"] = self.api("POST", "/storage/kv/namespaces", {"title": name})["id"]
            save(state)
        path = "/workers/scripts/" + name
        mime, body = multipart(asset("worker.mjs"), state["kv"], state["secret"], getattr(self, "tavily", ""))
        self.api("PUT", path, body, mime)
        self.api("POST", path + "/subdomain", {"enabled": True})
        self.api("PUT", path + "/schedules", [{"cron": "0 9-19 * * *"}])
        state["host"] = name + "." + domain["subdomain"] + ".workers.dev"
        save(state)


def remote_install(ip, state, password):
    ssh(ip, "cloud-init status --wait >/dev/null || test $? = 2")
    ssh(ip, "umask 077; mkdir -p ~/atlas-in && tar xzf - -C ~/atlas-in", asset("payload.tar.gz"))
    metadata = {k: state[k] for k in ("owner", "caller", "host", "daily_limit")}
    metadata["key"] = state["secret"]
    packet = json.dumps({"config": metadata, "password": password, "ip": ip}) + "\n"
    ssh(ip, "cd ~/atlas-in && sudo -n env DEBIAN_FRONTEND=noninteractive python3 sip/prepare.py --stdin",
        packet.encode(), live=True)


def daily():
    value = input("Avisos por relevancia sin cupo [Intro], 0 para pausar o un máximo diario > ").strip()
    if not value or value.lower() == "auto":
        return -1
    require(value.isascii() and value.isdigit(), "Usa Intro, 0 o un número positivo.")
    return int(value)


def describe(limit):
    if limit < 0:
        return "avisos por relevancia sin cupo diario"
    return "pausa de avisos" if not limit else "hasta " + str(limit) + " avisos al día"


def search_key():
    print("Radar25 Canarias rota por siete islas. Tavily Free recibe nombres comerciales públicos, actividad, municipio e isla.")
    print("Usa una cuenta gratuita sin pago por uso. Intro desactiva la búsqueda, incluso al actualizar.")
    value = getpass.getpass("Clave API de Tavily (opcional) > ").strip()
    require(not value or re.fullmatch(r"tvly-[A-Za-z0-9_-]{10,240}", value), "Revisa la clave de Tavily.")
    return value


def manage(ip, state):
    print("Worker:", "https://" + state["host"])
    print("El iPhone debe tener activa la cuenta Linphone", state["owner"])
    cli = "cd /opt/atlas && sudo -n -u asterisk ./venv/bin/python -m atlas.sip "
    while True:
        action = input("\n1 Probar llamada   2 Activar o ajustar   3 Pausar   4 Comprobar   5 Radar25   6 Actualizar Worker   0 Salir > ").strip()
        if action == "5":
            print("Panel privado en https://" + state["host"] + "/radar")
            if input("¿Estás en privado y quieres mostrar la clave de acceso en esta terminal? [s/N] ").lower() == "s":
                print(state["secret"])
            continue
        if action == "6":
            confirm("Actualizar Worker y módulo SIP con informe diario a las 16:00 canarias si el horario está activo. Mantiene KV y clave. Se perderán ajustes manuales como TOPIC o ATLAS_SITES.")
            cf = Cloudflare(state["account"], getpass.getpass("Token API de Cloudflare > ").strip())
            domain = cf.check()
            require(domain and state["name"] + "." + domain.get("subdomain", "") + ".workers.dev" == state["host"]
                    and state.get("kv"), "Comprueba la cuenta, el dominio y KV.")
            cf.tavily = search_key()
            cf.deploy(state, domain)
            ssh(ip, "umask 077; mkdir -p ~/atlas-in && tar xzf - -C ~/atlas-in atlas/sip.py && "
                "sudo -n install -m 644 ~/atlas-in/atlas/sip.py /opt/atlas/atlas/sip.py.new && "
                "sudo -n mv /opt/atlas/atlas/sip.py.new /opt/atlas/atlas/sip.py", asset("payload.tar.gz"))
            print("Worker y llamadas salientes actualizados. Usa 5 para entrar en Radar25.")
            continue
        if action in ("", "0"):
            return
        if action == "3":
            ssh(ip, "sudo -n systemctl disable --now atlas-sip.timer && sudo -n systemctl stop atlas-sip.service", live=True)
            print("Automatización detenida.")
            continue
        if action not in ("1", "2", "4"):
            continue
        if action == "2":
            limit = daily() if state.get("tested") else state["daily_limit"]
            require(state.get("tested"), "Prueba y confirma antes el sonido en ambos sentidos.")
            confirm("Programar " + describe(limit) + " para " + state["owner"] +
                    " entre las 10 y las 20 de Canarias. Si está activo, incluye un informe adicional diario a las 16:00.")
            ssh(ip, "cd ~/atlas-in && sudo -n python3 sip/manage.py " + str(limit), live=True)
            state["daily_limit"] = limit
            save(state)
            print("Límite actualizado.")
            continue
        reg = ssh(ip, "sudo -n asterisk -rx 'pjsip show registrations'").decode()
        require(any("atlas-reg" in line and "Registered" in line for line in reg.splitlines()),
                "Linphone aún no está registrado. Espera o revisa las credenciales SIP de ATLAS.")
        ssh(ip, cli + "check", live=True)
        if action == "1":
            confirm("Llamar ahora una vez a " + state["owner"] + "@sip.linphone.org. Se procesará tu voz en Cloudflare.")
            ssh(ip, cli + "test", b"LLAMAR\n", live=True)
            if input("¿Has contestado con el iPhone bloqueado y oído audio en ambos sentidos? [s/N] ").lower() == "s":
                state["tested"] = True
                save(state)
                if state["daily_limit"] and input("¿Activar " + describe(state["daily_limit"]) +
                        " para " + state["owner"] + " de 10 a 20 e informe diario adicional a las 16:00 canarias? [s/N] ").lower() == "s":
                    ssh(ip, "cd ~/atlas-in && sudo -n python3 sip/manage.py " + str(state["daily_limit"]), live=True)


def main():
    if "--comprobar" in sys.argv:
        require(asset("payload.tar.gz") and all(p in asset("worker.mjs") for p in
                (b"/pending", b"/market", b"/radar", b"/brief", b"datastore_search", b"87741d75", b"18573636")), "Paquete incompleto.")
        print("Paquete ATLAS correcto. Prueba local sin red ni instalación.")
        return
    tenant = os.environ.get("OCI_TENANCY", "")
    require(tenant.startswith("ocid1.tenancy.") and shutil.which("oci") and shutil.which("ssh"),
            "Ejecuta python3 ATLAS.pyz en Oracle Cloud Shell con red pública.")
    require(sys.stdin.isatty(), "Usa la terminal interactiva.")
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    state_path = ROOT / "state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {
        "tenant": tenant, "name": "atlas-" + secrets.token_hex(7), "secret": secrets.token_hex(24)}
    require(tenant == state["tenant"], "Se ha cambiado de cuenta de Oracle.")
    source = source_ip()
    domains, image = preflight(tenant, state)
    if not state.get("installed"):
        if not state.get("host"):
            account = input("ID de la cuenta Cloudflare (32 caracteres) > ").strip().lower()
            require(state.get("account", account) == account, "Usa la misma cuenta Cloudflare.")
            cf = Cloudflare(account, getpass.getpass("Token API de Cloudflare > ").strip())
            domain = cf.check()
            cf.tavily = search_key()
            state["account"] = account
        for role, name in (("owner", "iPhone"), ("caller", "ATLAS")):
            state[role] = input("Usuario Linphone de " + name + " sin @sip.linphone.org > ").strip()
            require(re.fullmatch("[a-z][a-z0-9._-]{2,62}", state[role]), "Identificador SIP inválido.")
        require(state["caller"] != state["owner"], "Se necesitan dos cuentas distintas.")
        password = getpass.getpass("Contraseña SIP del emisor ATLAS > ")
        require(re.fullmatch("[a-zA-Z0-9._!@%+=-]{8,128}", password), "Contraseña incompatible con SIP.md.")
        state["daily_limit"] = daily()
        print("Usa solo cuentas nuevas gratuitas sin otras cargas. No se puede verificar la factura del proveedor.")
        print("Oracle", region(), "·", state["name"], "· A1 Flex 1 OCPU, 4 GB, 50 GB, IPv4.")
        print("Red propia, SSH desde tu Cloud Shell y UDP 10000–10009 para audio. Asterisk y Piper en la VM.")
        print("Worker público con API protegida, KV y consultas horarias durante el día. Coste previsto 0 en Free.")
        print("La VM quedará escuchando llamadas de", state["owner"], "a", state["caller"], "a cualquier hora.")
        print("Solo se llamará a", state["owner"], "si autorizas una prueba o el horario. Audio procesado en Cloudflare.")
        confirm("Confirma que las dos cuentas son Free, dispones de esas cuotas y autorizas este despliegue.")
        save(state)
    elif state.get("source") != source:
        confirm("Permitir administración SSH de tu VM desde la IP actual de Cloud Shell " + source)
    ip = provision(state, source, domains, image)
    if not state.get("installed"):
        if not state.get("host"):
            print("Preparando Cloudflare…")
            cf.deploy(state, domain)
        print("Preparando telefonía en la VM. Puede tardar varios minutos.")
        remote_install(ip, state, password)
        state["installed"] = True
        save(state)
    manage(ip, state)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Cancelado. Los recursos ya creados se conservan.")
        sys.exit(1)
    except Exception as e:
        print("ATLAS se ha detenido.", str(e) if isinstance(e, RuntimeError) else type(e).__name__)
        print("No se borraron recursos. Revisa la consola y conserva ~/.atlas-casa para retomar el proceso.")
        sys.exit(1)
