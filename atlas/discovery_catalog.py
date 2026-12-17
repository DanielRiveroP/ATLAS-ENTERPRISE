"""Exploration seeds are search hypotheses. Sources decide which ones advance."""

from dataclasses import dataclass

from .discovery_sources import Search


@dataclass(frozen=True)
class Lead:
    key: str
    family: str
    title: str
    audience: str
    demand: Search
    alternatives: tuple[Search, ...]
    required: tuple[tuple[str, ...], ...]
    metric: str
    risk: str
    automation: str
    monetization: str
    prototype: str
    alternative_phrases: tuple[str, ...] = ()


CATALOG = (
    Lead(
        "csv-merge", "herramientas_web", "Unir CSV con columnas distintas desde el navegador",
        "Personas que consolidan exportaciones tabulares sin escribir scripts",
        Search("stack", "merge csv"),
        (Search("github", "csv merge"),),
        (("csv", "csvs"), ("merge", "merging", "combine", "concatenate")),
        "Uniones correctas, diferencias detectadas y tiempo frente al método habitual",
        "Pérdida de columnas, formatos ambiguos y privacidad de los archivos",
        "Detectar columnas, previsualizar la unión y verificar los registros dentro del navegador",
        "Licencia por funciones avanzadas, como perfiles de unión reutilizables",
        "Una pantalla local que une dos CSV sintéticos y muestra los conflictos",
        ("merge csv", "csv merge", "merge csvs", "combine csv", "csv combine", "concatenate csv"),
    ),
    Lead(
        "wordpress-restore", "afiliacion", "Comparador de restauración de copias de WordPress",
        "Personas que administran sitios WordPress pequeños",
        Search("stack", "backup restore", "wordpress"),
        (Search("wordpress", "backup restore"),),
        (("backup", "backups"), ("restore", "restoring", "restoration")),
        "Restauraciones completas y tiempo registrado usando la misma copia de prueba",
        "Conflictos de interés, incompatibilidades y pérdida de datos al restaurar",
        "Ejecutar pruebas repetibles sobre copias de demostración y comparar resultados",
        "Comisión solo si existe un programa verificado, con afiliación identificada",
        "Ficha comparativa privada de restauración en instalaciones de prueba",
    ),
    Lead(
        "gmail-attachments", "automatizacion_empresarial", "Clasificar adjuntos de Gmail con revisión previa",
        "Pequeños equipos que ordenan archivos entrantes por reglas repetitivas",
        Search("stack", "gmail attachments", "webapps"),
        (Search("github", "gmail attachment"),),
        (("gmail",), ("attachment", "attachments"), ("save", "download", "automate", "automating",
                                                  "automated", "move", "export", "extract", "downloader")),
        "Archivos bien clasificados, errores de enrutamiento y tiempo de revisión",
        "Acceso al correo, exposición de adjuntos y clasificación equivocada",
        "Clasificar adjuntos sintéticos y preparar un resumen de revisión; usar OAuth solo en una fase autorizada",
        "Configuración inicial y una cuota de mantenimiento si se verifica interés",
        "Simulador local con mensajes y archivos ficticios, sin conectar cuentas",
    ),
    Lead(
        "invoice-parse", "micro_saas", "Revisión de campos de facturas PDF antes de exportar",
        "Equipos pequeños que introducen campos de factura de forma manual",
        Search("stack", "extract invoice pdf"),
        (Search("github", "invoice pdf parse"), Search("github", "invoice pdf extract")),
        (("invoice", "invoices"), ("pdf",), ("extract", "extraction", "parse", "parsing",
                                             "parser", "ocr", "extractor")),
        "Exactitud de campos sobre muestras sintéticas y tiempo de corrección",
        "Datos personales, OCR inexacto y dependencia de formatos de factura",
        "Extraer campos de PDFs de muestra y enviar ambigüedades a revisión humana",
        "Suscripción por volumen de documentos revisados",
        "Demo privada de revisión y exportación con facturas inventadas y marcadas como prueba",
    ),
    Lead(
        "budget-sheet", "productos_digitales", "Plantilla de presupuesto con categorías editables",
        "Personas que ya gestionan su presupuesto en hojas de cálculo",
        Search("stack", "google sheets budget", "webapps"),
        (Search("github", "spreadsheet budget"),),
        (("budget", "budgeting"), ("spreadsheet", "spreadsheets", "sheet", "sheets")),
        "Tiempo para clasificar movimientos de ejemplo y corregir categorías erróneas",
        "Dependencia del formato bancario y necesidad de instrucciones claras",
        "Preparar categorías editables y comprobaciones de importación con datos ficticios",
        "Venta de una plantilla con instrucciones y actualizaciones delimitadas",
        "Hoja privada con una muestra sintética y una tarea de uso guiada",
    ),
    Lead(
        "barcode-mobile", "apps_moviles", "Escáner móvil de códigos de barras con registro local",
        "Personas que escanean códigos y necesitan conservar los resultados en el teléfono",
        Search("stack", "barcode scanner", "android"),
        (Search("apple", "barcode scanner inventory"), Search("github", "barcode scanner")),
        (("barcode", "barcodes"), ("scan", "scanner", "scanning", "scanners")),
        "Lecturas correctas y tiempo por artículo en un lote de prueba",
        "Permisos de cámara, lecturas duplicadas y compatibilidad por dispositivo",
        "Validar códigos, detectar duplicados y exportar el inventario de muestra",
        "Compra única por exportación y funciones de inventario",
        "Interfaz de prueba sin cámara con códigos ficticios y registro local",
    ),
    Lead(
        "youtube-subtitles", "contenido_digital", "Guía práctica de subtítulos para creadores de YouTube",
        "Creadores que preparan o revisan subtítulos de sus vídeos",
        Search("stack", "youtube subtitles", "webapps"),
        (Search("github", "youtube subtitles"),),
        (("youtube",), ("subtitle", "subtitles", "captions")),
        "Subtítulos corregidos y tiempo de revisión frente al flujo habitual",
        "Derechos de autor, traducciones deficientes y cambios de plataforma",
        "Revisar subtítulos de muestra y preparar ejemplos con material propio",
        "Guía o curso corto de pago si se verifica disposición a comprar",
        "Lección privada que compara dos flujos con un vídeo propio o sintético",
    ),
    Lead(
        "sokoban", "videojuegos_independientes", "Prototipo original de rompecabezas de empujar cajas",
        "Jugadores de rompecabezas por turnos con reglas claras",
        Search("stack", "sokoban", "gaming"),
        (Search("itch", "sokoban"),),
        (("sokoban",),),
        "Partidas completadas, abandonos y si la persona vuelve al prototipo",
        "Mercado saturado, alcance de niveles y diferenciación sin copiar contenido",
        "Medir partidas locales y verificar soluciones de niveles originales",
        "Venta única de un juego original tras validar interés",
        "Rompecabezas local con niveles, nombre y arte propios",
    ),
)
