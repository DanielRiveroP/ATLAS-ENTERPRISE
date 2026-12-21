"""Handle conversational controls before generation. No calls to a model."""
from .radar import key
import re


def control(text):
    phrase = key(text)
    if re.search(r"\b(no|nunca|sin)\b", phrase):
        return ""
    phrase = re.sub(r"\b(atlas|oye|por favor|porfa|ahora|ya|gracias|vale|ok|puedes|quiero que|vamos a)\b", " ", phrase)
    phrase = " ".join(phrase.split())
    if re.fullmatch(r"(cuelga|colgar|cuelgues|corta|cortar|termina|terminar|finaliza|finalizar|"
                    r"acaba|acabar|desconecta|cerrar|cierra|para|parar|deten|detener) (la |esta )?"
                    r"(llamada|sesion|conversacion|comunicacion)", phrase) or phrase in {
            "cuelga", "colgar", "cuelga el telefono", "desconecta", "salir", "terminar", "adios",
            "hasta luego", "hasta pronto", "nos vemos", "fin de llamada", "eso es todo", "hablamos luego"}:
        return "end"
    if re.fullmatch(r"(para|parar|parate|detente|deten|detener|stop|basta|calla|callate|silencio|"
                    r"pausa|pausar|espera|espera un momento|espera un segundo|un momento|un segundo|deja de hablar|dejar de hablar|"
                    r"dejame hablar|escuchame|suficiente|corta|corta eso|para de hablar|para para)", phrase):
        return "pause"
    return ""
