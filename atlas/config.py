"""Validate local configuration before opening databases or network connections."""

from dataclasses import dataclass, field
from pathlib import Path
import re
import tomllib

from .hardware import Hardware, detect


@dataclass(frozen=True)
class Profile:
    model: str
    coding: str
    context_tokens: int
    max_model_mib: int
    reserve_vram_mib: int
    reserve_ram_mib: int
    keep_alive_seconds: int


PROFILES = {
    "cpu": Profile("qwen2.5:1.5b", "qwen2.5:1.5b", 2048, 1600, 0, 2048, 0),
    "laptop": Profile("qwen2.5:1.5b", "qwen2.5:1.5b", 3072, 2000, 768, 2048, 0),
    "desktop8": Profile("qwen2.5:7b", "qwen2.5-coder:7b", 4096, 6000, 1024, 3072, 60),
    "desktop12": Profile("qwen2.5:7b", "qwen2.5-coder:7b", 8192, 9500, 1536, 4096, 90),
}


def automatic_profile(hardware: Hardware) -> str:
    gpu = hardware.gpu
    if gpu is None or gpu.total_mib < 2500:
        return "cpu"
    if gpu.total_mib >= 11500:
        return "desktop12"
    if gpu.total_mib >= 7800:
        return "desktop8"
    return "laptop"


def validate_model(name: str) -> str:
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,62}:[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}", name)
        or "cloud" in name.casefold()
        or "remote" in name.casefold()
    ):
        raise ValueError("Indica un modelo local con etiqueta explícita, como qwen2.5:1.5b.")
    return name


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    model: str = "qwen2.5:1.5b"
    ollama_port: int = 11434
    context_tokens: int = 3072
    output_tokens: int = 512
    timeout_seconds: int = 180
    hardware_profile: str = "laptop"
    models: dict[str, str] = field(default_factory=dict)
    max_model_mib: int = 2000
    reserve_vram_mib: int = 768
    reserve_ram_mib: int = 2048
    keep_alive_seconds: int = 0

    def model_for(self, task: str) -> str:
        return self.models.get(task, self.model)

    @classmethod
    def load(cls, candidate: Path | None, *, hardware: Hardware | None = None) -> "Settings":
        path = (candidate or Path("atlas.local.toml")).resolve()
        if path.exists() or candidate is not None:
            with path.open("rb") as source:
                values = tomllib.load(source)
        else:
            values = {}
        allowed = set(cls.__dataclass_fields__)
        if unknown := values.keys() - allowed:
            raise ValueError(f"Claves de configuración desconocidas: {', '.join(sorted(unknown))}.")
        data_dir = values.pop("data_dir", "data")
        if not isinstance(data_dir, str) or not data_dir.strip():
            raise ValueError("data_dir debe ser una ruta.")
        requested = values.pop("hardware_profile", "auto")
        if not isinstance(requested, str) or (requested != "auto" and requested not in PROFILES):
            raise ValueError("Perfil inválido. Elige auto, cpu, laptop, desktop8 o desktop12.")
        tier = automatic_profile(hardware if hardware is not None else detect()) if requested == "auto" else requested
        defaults = PROFILES[tier]
        models = values.pop("models", {})
        if not isinstance(models, dict) or models.keys() - {"generate", "research", "coding"}:
            raise ValueError("La tabla models admite generate, research y coding.")
        for model in models.values():
            validate_model(model)
        # A legacy single-model override keeps its meaning for all routes.
        coding = {"coding": defaults.coding} if "model" not in values else {}
        options = {
            "model": defaults.model, "context_tokens": defaults.context_tokens,
            "max_model_mib": defaults.max_model_mib, "reserve_vram_mib": defaults.reserve_vram_mib,
            "reserve_ram_mib": defaults.reserve_ram_mib, "keep_alive_seconds": defaults.keep_alive_seconds,
        }
        settings = cls((path.parent / data_dir).resolve(), hardware_profile=tier,
                       models=coding | models, **(options | values))
        validate_model(settings.model)
        for key, minimum, maximum in (
            ("ollama_port", 1, 65535),
            ("context_tokens", 512, 32768),
            ("output_tokens", 1, 2048),
            ("timeout_seconds", 1, 900),
            ("max_model_mib", 1, 131072),
            ("reserve_vram_mib", 0, 131072),
            ("reserve_ram_mib", 256, 262144),
            ("keep_alive_seconds", 0, 900),
        ):
            value = getattr(settings, key)
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(f"{key} debe ser un entero entre {minimum} y {maximum}.")
        if settings.output_tokens >= settings.context_tokens:
            raise ValueError("output_tokens debe ser menor que context_tokens.")
        return settings
