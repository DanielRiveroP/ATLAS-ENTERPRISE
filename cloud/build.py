"""Bundle the same mobile page and public registry URL, without private files."""
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from atlas.radar import REGISTRY

html = (root / "atlas/phone.html").read_text(encoding="utf-8")
html = html.replace("const cloud=false;", "const cloud=true;").replace(
    "El audio se procesa en tu PC.", "Cloudflare recibe tu voz y tus preguntas. Safari lee las respuestas.")
if "const cloud=true;" not in html:
    raise RuntimeError("Comprueba la página del teléfono.")
template = (root / "cloud/worker.mjs").read_text(encoding="utf-8")
market = (root / "cloud/market.mjs").read_text(encoding="utf-8")
market += "\n" + (root / "cloud/search.mjs").read_text(encoding="utf-8")
market += "\n" + (root / "cloud/expansion.mjs").read_text(encoding="utf-8")
panel = (root / "cloud/panel.html").read_text(encoding="utf-8")
panel = panel.replace("// ECONOMICS", market[market.index("const money="):market.index("function demand(")])
template = template.replace('"ATLAS_PANEL"', json.dumps(panel)).replace("// ATLAS_MARKET", market)
bundle = template.replace('"ATLAS_CSV"', json.dumps(REGISTRY)).replace('"ATLAS_HTML"', json.dumps(html))
out = root / "data/atlas-worker.mjs"
out.parent.mkdir(exist_ok=True)
out.write_text(bundle, encoding="utf-8")
print(out)
