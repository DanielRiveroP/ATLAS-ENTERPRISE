"""Terminal and spoken entry points. External writes stay in the local owner CLI."""
from getpass import getpass
import json
import os
from pathlib import Path
from time import sleep, time
import sys
from uuid import UUID

from .assistant import Assistant, paused, question
from .audio import Audio
from .intent import control
from .radar import Radar, TYPES, key
from .radar_crm import destination, notion, sync, reconcile
from .runtime import inference_slot


def install(commands):
    commands.add_parser("desk", help="Panel interactivo de ATLAS en español")
    voice = commands.add_parser("voice", help="Conversación de solo lectura")
    voice.add_argument("--text", action="store_true", help="Usar el teclado sin micrófono")
    voice.add_argument("--mute", action="store_true", help="No reproducir voz")
    voice.add_argument("--doctor", action="store_true", help="Comprobar motores sin grabar")
    voice.add_argument("--hands-free", action="store_true", help="Alternar escucha y respuesta hasta decir salir")
    radar = commands.add_parser("radar", help="Radar25 · Tenerife")
    radar.add_argument("action", choices=("scan", "list", "brief", "check", "sync", "reconcile", "watch"))
    radar.add_argument("--limit", type=int, default=5, choices=range(1, 21))
    radar.add_argument("--file", type=Path, help="CSV local de turismo activo")
    radar.add_argument("--java", action="store_true", help="Leer un CSV producido por el módulo Java")
    radar.add_argument("--types", default=TYPES, help="Actividades separadas por coma")
    radar.add_argument("--no-web", action="store_true", help="Omitir nuevas consultas de webs")
    radar.add_argument("--searx-port", type=int, help="Puerto de SearXNG en 127.0.0.1, JSON habilitado")


def show(data):
    print(json.dumps(data, ensure_ascii=False, indent=2), flush=True)


def converse(assistant, audio, *, text=False, mute=False, hands_free=False):
    if not text or not mute:
        try:
            state = audio.info()
        except (RuntimeError, ValueError, OSError) as exc:
            print("Diagnóstico de voz:", exc)
            state = {}
        if not text and not state.get("asr"):
            print("No hay reconocimiento español local. Continúa por teclado.")
            text = True
        if not mute and not state.get("tts"):
            print("Sin síntesis española local. Las respuestas se mostrarán en pantalla.")
            mute = True
    print("ATLAS · Resumen / candidatos / siguiente empresa / web / pregunta / propuestas / salir")
    if hands_free and not text:
        print("Escucha por turnos activa. Di salir o pulsa Ctrl+C para terminar. No se guarda audio.")
    silent_turns = 0
    while True:
        try:
            line = "" if hands_free and not text else input("Tú > " if text else "Intro para hablar o escribe > ")
        except EOFError:
            return
        if not line.strip() and not text:
            if paused(assistant.store):
                print("Escucha suspendida por gaming. Continúa por teclado.")
                text = True
                continue
            try:
                # A local recognizer cannot compete with the resident inference worker.
                with inference_slot():
                    if paused(assistant.store):
                        text = True
                        continue
                    print("Escuchando…", flush=True)
                    line = audio.hear()
            except (RuntimeError, ValueError, OSError) as exc:
                print("Escucha no disponible. Continúa por teclado.", exc)
                text = True
                continue
            print("Tú >", line or "(sin voz reconocida)")
        if not line.strip():
            if hands_free and not text:
                silent_turns += 1
                if silent_turns >= 3:
                    print("Escucha detenida tras tres turnos en silencio.")
                    return
                sleep(0.25)
            continue
        silent_turns = 0
        if control(line) == "end":
            return
        if control(line) == "pause":
            continue
        reply = assistant.answer(line)
        print("ATLAS >", reply, flush=True)
        if not mute and not paused(assistant.store):
            try:
                audio.say(reply)
            except (RuntimeError, ValueError, OSError) as exc:
                print("Voz desactivada durante esta sesión.", exc)
                mute = True


def watch(radar, scan, delay=sleep):
    print("Actualización semanal local. Ctrl+C para salir. No se escribirá en Notion.", flush=True)
    while True:
        row = radar.store.queries("SELECT saved FROM radar_cache WHERE id='weekly'")
        if row and row[0]["saved"] + 604800 > time():
            delay(60)
            continue
        if paused(radar.store):
            delay(20)
            continue
        try:
            show(scan())
            with radar.store.transaction() as db:
                db.execute("INSERT OR REPLACE INTO radar_cache VALUES ('weekly', ?, '')", (int(time()),))
        except (OSError, RuntimeError, ValueError) as exc:
            print("Reintento en una hora.", exc, flush=True)
            delay(3600)


def crm_dialog(radar, write):
    if not os.environ.get("ATLAS_NOTION_SOURCE"):
        source = input("ID de la fuente Companies de Notion > ").strip()
        os.environ["ATLAS_NOTION_SOURCE"] = str(UUID(source))
    destination()
    if os.environ.get("NOTION_TOKEN"):
        return sync(radar, write=write)
    if not sys.stdin.isatty():
        raise ValueError("Abre una terminal interactiva para introducir tu token de Notion.")
    token = getpass("Token de Notion para esta consulta (oculto) > ").strip()
    if not token:
        raise ValueError("Consulta cancelada.")
    return sync(radar, write=write, post=lambda path, body: notion(path, body, token=token))


def desk(radar, assistant, audio):
    print("\n  A T L A S   /   ENTERPRISE     •     CONTROL LOCAL\n")
    while True:
        print("1   Diagnóstico de voz       2   Actualizar Tenerife y webs")
        print("3   Consultar candidatos     4   Hablar con ATLAS")
        print("5   Chat por teclado         6   Comparar con Notion")
        print("7   Revisar altas en Notion  8   Conversación manos libres")
        print("9   Comprobar IA local       V   Probar voz sin micrófono")
        print("0   Salir")
        try:
            choice = input("Elige > ").strip()
            if choice == "0":
                return
            if choice == "1":
                show(audio.info())
            elif choice.lower() == "v":
                if paused(radar.store):
                    print("Voz en pausa por gaming.")
                else:
                    audio.say("Buenas tardes. Soy Atlas. Cuando quieras, podemos revisar las oportunidades de hoy.")
            elif choice == "2":
                port = os.environ.get("ATLAS_SEARX_PORT")
                show(radar.refresh(port=int(port) if port else None))
            elif choice == "3":
                show(radar.leads()[:5])
            elif choice in {"4", "5", "8"}:
                converse(assistant, audio, text=choice == "5", mute=choice == "5", hands_free=choice == "8")
            elif choice in {"6", "7"}:
                show(crm_dialog(radar, write=choice == "7"))
            elif choice == "9":
                print("Modelo configurado:", assistant.gateway.settings.model_for("generate"))
                show(assistant.gateway.check())
        except EOFError:
            return
        except (ValueError, RuntimeError, OSError) as exc:
            print("ATLAS:", exc)


def launch(args, store, gateway):
    radar = Radar(store)
    if args.command == "desk":
        desk(radar, Assistant(radar, gateway), Audio())
    elif args.command == "voice":
        if args.doctor:
            show(Audio().info())
        else:
            converse(Assistant(radar, gateway), Audio(), text=args.text, mute=args.mute, hands_free=args.hands_free)
    elif args.action in {"scan", "watch"}:
        def scan():
            return radar.refresh(file=args.file, java=args.java, types=args.types,
                                 web=not args.no_web, port=None if args.no_web else args.searx_port,
                                 limit=args.limit)
        if args.action == "watch":
            watch(radar, scan)
        else:
            show(scan())
    elif args.action == "list":
        show(radar.leads()[:args.limit])
    elif args.action == "brief":
        for lead in radar.leads()[:args.limit]:
            show({"company": lead["name"], "evidence": lead["sites"], **question(lead, store, gateway)})
    elif args.action == "reconcile":
        show(reconcile(radar))
    else:
        show(sync(radar, write=args.action == "sync", limit=args.limit))
    return 0
