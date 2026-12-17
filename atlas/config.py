"""Validate local configuration before opening databases or network connections."""

from dataclasses import dataclass
from pathlib import Path
import re
import tomllib


def validate_model(name: str) -> str:
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,62}:[a-z0-9][a-z0-9_.-]{0,62}", name)
        or "cloud" in name
        or "remote" in name
    ):
        raise ValueError("Indica un modelo local con etiqueta explícita, como qwen2.5:1.5b.")
    return name


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    model: str = "qwen2.5:1.5b"
    ollama_port: int = 11434
    context_tokens: int = 2048
    output_tokens: int = 256
    timeout_seconds: int = 180

    @classmethod
    def load(cls, candidate: Path | None) -> "Settings":
        path = (candidate or Path("atlas.local.toml")).resolve()
        if path.exists() or candidate is not None:
            with path.open("rb") as source:
                values = tomllib.load(source)
        else:
            values = {}
        allowed = {"data_dir", "model", "ollama_port", "context_tokens", "output_tokens", "timeout_seconds"}
        if unknown := values.keys() - allowed:
            raise ValueError(f"Claves de configuración desconocidas: {', '.join(sorted(unknown))}.")
        data_dir = values.pop("data_dir", "data")
        if not isinstance(data_dir, str) or not data_dir.strip():
            raise ValueError("data_dir debe ser una ruta.")
        settings = cls((path.parent / data_dir).resolve(), **values)
        validate_model(settings.model)
        for key, minimum, maximum in (
            ("ollama_port", 1, 65535),
            ("context_tokens", 512, 32768),
            ("output_tokens", 1, 2048),
            ("timeout_seconds", 1, 900),
        ):
            value = getattr(settings, key)
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(f"{key} debe ser un entero entre {minimum} y {maximum}.")
        if settings.output_tokens >= settings.context_tokens:
            raise ValueError("output_tokens debe ser menor que context_tokens.")
        return settings
