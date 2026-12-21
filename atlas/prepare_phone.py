"""Download the optional Spanish recognition model only on explicit launcher consent."""
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile


def prepare():
    target = Path("data/vosk-model-small-es-0.42")
    if target.joinpath("am/final.mdl").is_file():
        return
    target.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp) / "es.zip"
        with urlopen("https://alphacephei.com/vosk/models/" + target.name + ".zip", timeout=90) as r:
            if not r.url.startswith("https://"):
                raise ValueError("Se requiere HTTPS")
            with path.open("wb") as out:
                while data := r.read(65536):
                    if out.tell() + len(data) > 65_000_000:
                        raise ValueError("Descarga demasiado grande")
                    out.write(data)
        with ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > 180_000_000:
                raise ValueError("Modelo demasiado grande")
            for name in z.namelist():
                if not name.startswith(target.name + "/") or ".." in name or "\\" in name or ":" in name:
                    raise ValueError("Ruta de modelo inesperada")
            z.extractall(tmp)
        folder = Path(tmp) / target.name
        if not (folder / "am/final.mdl").is_file() or target.exists():
            raise ValueError("Comprueba el modelo de Vosk en data")
        folder.rename(target)


if __name__ == "__main__":
    prepare()
