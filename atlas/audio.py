"""Local speech only. No shell interpolation, cloud recognizers or saved recordings."""
import json
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
from time import monotonic
import wave

from .runtime import inference_slot

# Windows PowerShell 5.1 ships with the desktop .NET runtime. The script is constant.
# Utterances travel over stdin as data, never in the command line.
PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$inputData = [Console]::In.ReadToEnd() | ConvertFrom-Json
$rec = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
    Where-Object { $_.Culture.TwoLetterISOLanguageName -eq 'es' } | Select-Object -First 1
if ($inputData.mode -eq 'hear') {
    if (-not $rec) { throw 'Falta reconocimiento es' }
    $engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($rec)
    try {
        $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
        $engine.SetInputToDefaultAudioDevice()
        $answer = $engine.Recognize([TimeSpan]::FromSeconds(8))
        if ($answer -and $answer.Confidence -ge 0.48) {
            [Console]::Write($answer.Text)
        }
    } finally { $engine.Dispose() }
} else {
    $speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    try {
        $voice = $null
        try {
            $voice = $speaker.GetInstalledVoices() |
              Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'es' } |
              Select-Object -First 1
        } catch {
            if ($inputData.mode -ne 'info') { throw }
        }
        if ($inputData.mode -eq 'info') {
            [Console]::Write((@{tts = [bool]$voice; asr = [bool]$rec} | ConvertTo-Json -Compress))
        } else {
            if (-not $voice) { throw 'Falta voz es' }
            $speaker.SelectVoice($voice.VoiceInfo.Name)
            $speaker.Speak([string]$inputData.text)
        }
    } finally { $speaker.Dispose() }
}
"""


def windows(mode, text=""):
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        p = subprocess.run([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", PS],
                           input=json.dumps({"mode": mode, "text": text}).encode(),
                           env={k: v for k, v in os.environ.items() if k.upper() != "NOTION_TOKEN"},
                           capture_output=True, timeout=100 if mode == "say" else 30)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Tiempo de voz agotado. Prueba una frase más breve.") from exc
    if p.returncode:
        raise RuntimeError("Comprueba las voces españolas de Windows, el dictado local y el micrófono.")
    return p.stdout.decode("utf-8-sig").strip()


class Audio:
    def __init__(self):
        self.vosk_path = os.environ.get("ATLAS_VOSK_MODEL")
        self.model = None
        self.piper_path = os.environ.get("ATLAS_PIPER_MODEL") if os.name == "nt" else None
        self.speaker = None
        self.cinema = os.environ.get("ATLAS_CINEMA") == "1"

    def info(self):
        from importlib.util import find_spec
        try:
            state = (json.loads(windows("info")) if os.name == "nt"
                     else {"tts": bool(shutil.which("espeak-ng")), "asr": False})
        except (ValueError, RuntimeError, OSError):
            if not self.piper_path:
                raise
            state = {"asr": False, "tts": False}
        if self.piper_path:
            state["tts"] = bool(find_spec("piper_tts") and Path(self.piper_path).is_file()
                                and Path(self.piper_path + ".json").is_file())
            state["speaker"] = "Piper / " + Path(self.piper_path).stem
        if self.vosk_path:
            state["asr"] = bool(find_spec("sounddevice") and find_spec("vosk") and
                                Path(self.vosk_path, "am", "final.mdl").is_file())
        state["recognizer"] = "vosk" if self.vosk_path else ("System.Speech" if os.name == "nt" else "sin configurar")
        return state

    def say(self, text):
        if self.piper_path:
            import winsound
            with inference_slot():
                wav = self._synthesize(text[:1000])
            winsound.PlaySound(wav, winsound.SND_MEMORY)
        elif os.name == "nt":
            windows("say", text[:1000])
        else:
            try:
                subprocess.run(["espeak-ng", "-v", "es", "--stdin"], input=text[:1000].encode(),
                               check=True, timeout=100)
            except subprocess.SubprocessError as exc:
                raise RuntimeError("Falló la voz espeak-ng.") from exc

    def _synthesize(self, text):
        try:
            from piper_tts import PiperVoice, SynthesisConfig
            if self.speaker is None:
                self.speaker = PiperVoice.load(self.piper_path, use_cuda=False)
            settings = (SynthesisConfig(length_scale=1.10, sentence_silence=0.32,
                                        noise_scale=0.47, noise_w_scale=0.30)
                        if self.cinema else SynthesisConfig(length_scale=1.05, sentence_silence=0.20))
            data = BytesIO()
            with wave.open(data, "wb") as stream:
                self.speaker.synthesize_wav(text, stream, syn_config=settings)
            return data.getvalue()
        except Exception as exc:
            raise RuntimeError("Revisa Piper, el modelo .onnx y su .onnx.json. Puedes usar ATLAS.cmd.") from exc

    def hear(self):
        if self.vosk_path:
            return self._vosk()
        if os.name == "nt":
            return windows("hear")
        raise RuntimeError("Configura ATLAS_VOSK_MODEL en este equipo o usa --text.")

    def _vosk(self):
        try:
            import sounddevice as sd
            from vosk import Model, KaldiRecognizer
            if self.model is None:
                self.model = Model(self.vosk_path)
            rate = int(sd.query_devices(kind="input")["default_samplerate"])
            recognizer = KaldiRecognizer(self.model, rate)
            with sd.RawInputStream(samplerate=rate, channels=1, dtype="int16") as mic:
                end = monotonic() + 15
                while monotonic() < end:
                    data, _ = mic.read(max(1, rate // 8))
                    if recognizer.AcceptWaveform(bytes(data)):
                        text = json.loads(recognizer.Result()).get("text", "").strip()
                        if text:
                            return text
                return json.loads(recognizer.FinalResult()).get("text", "").strip()
        except ImportError as exc:
            raise RuntimeError("El perfil Vosk requiere vosk y sounddevice en tu entorno personal.") from exc
        except Exception as exc:
            raise RuntimeError("Revisa el modelo Vosk local y el dispositivo de entrada.") from exc
