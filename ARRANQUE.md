# ATLAS en casa

## Primera sesión en Windows

1. Extrae el ZIP en una carpeta privada. Con Python 3.11 o posterior y SQLite 3.37 o posterior, abre **ATLAS.cmd**. También puedes ejecutar `python -m atlas desk` desde la raíz. El menú no instala nada ni inicia servicios.
2. Pulsa **1** para el diagnóstico local. `asr` indica reconocimiento y `tts` indica síntesis. Si falta alguno, comprueba los componentes de voz españoles de Windows y los permisos del micrófono. La detección de motores [System.Speech](https://learn.microsoft.com/en-us/dotnet/api/system.speech.recognition.speechrecognitionengine.installedrecognizers) no prueba el hardware. **5** funciona por teclado.
3. Pulsa **2** para actualizar Tenerife por Internet y **3** para revisar los cinco primeros resultados. Puedes hablar mientras trabajas con los datos ya guardados aunque no tengas un modelo.
4. Pulsa **4** y después Intro para hablar una vez. **8** activa la conversación manos libres por turnos. Di «ATLAS, dame el resumen», «candidatos», «web», «pregunta», «siguiente empresa» y «salir». La escucha se detiene después de tres turnos vacíos consecutivos. No hay activación permanente, llamadas ni grabaciones en disco.
5. Pulsa **9** para comprobar la conexión y el modelo de Ollama. Las órdenes breves de consulta funcionan sin inferencia. Las preguntas abiertas y el borrador de entrevista utilizan el modelo local. Si falla el borrador, ATLAS ofrece una pregunta fija. El contexto incluye hasta tres turnos recientes. «Olvida la conversación» limpia ese historial.

## IA y sonido opcionales

Si ya tienes Ollama dedicado a ATLAS y el modelo indicado por **9**, puedes usarlo tal cual. Para configurar una instancia local en casa, cierra antes cualquier otra instancia que use el mismo puerto. En PowerShell ejecuta

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
ollama serve
```

En otra terminal, consulta `python -m atlas hardware`. Descarga solo el modelo que falte con `ollama pull qwen2.5:1.5b` para el perfil portátil o CPU, o `ollama pull qwen2.5:7b` para los sobremesas predeterminados. Comprueba con `python -m atlas doctor`. [Perfiles y límites de memoria](README.md#equipos-y-perfiles) · [Ollama local](https://docs.ollama.com/faq)

Si Windows carece de dictado español compatible, puedes preparar en casa un entorno con `python -m pip install vosk sounddevice`, extraer un [modelo pequeño de español de Vosk](https://alphacephei.com/vosk/models) fuera de Git y definir `$env:ATLAS_VOSK_MODEL = 'D:\Modelos\vosk-es'` apuntando a la carpeta que contiene `am`. Ejecuta `python -m atlas voice --doctor` en la misma terminal. Linux usa Vosk para reconocimiento y espeak-ng para hablar. La salida requiere una voz instalada. No se envía audio a proveedores.

## Radar25 y webs

El [Registro de Turismo Activo de Canarias](https://datos.canarias.es/catalogos/general/dataset/actividades-de-turismo-activo-inscritas-en-el-registro-general-turistico-de-canarias/resource/b56bdbed-8ce8-419d-ad78-78230cf20f65) aporta nombres, referencias y actividades. Se agrupan nombres normalizados en Tenerife. Puede haber homónimos, varias marcas del mismo operador o empresas inactivas. Comprueba la identidad, los canales de venta y la necesidad real con una entrevista.

- `python -m atlas radar scan` actualiza la lista activa. Cruza nombres con webs de [OpenStreetMap](https://www.openstreetmap.org/copyright) mediante [Overpass](https://wiki.openstreetmap.org/wiki/Overpass_API). Guarda la consulta correcta durante 24 horas. Si falla, revisa `warnings`. Se conservan coincidencias anteriores con las mismas referencias. `manual_search` abre una consulta solo si tú sigues el enlace.
- Para aportar tus propias coincidencias, guarda un objeto JSON como `{"Nombre comercial":"https://www.example.org"}` en `data/radar-sites.local.json`. Es privado y cada enlace se marca como candidato. Revisa las webs antes de usarlas.
- Para búsquedas automáticas adicionales, si tienes [SearXNG](https://docs.searxng.org/dev/search_api) en el equipo con JSON habilitado, usa `python -m atlas radar scan --searx-port 8080 --limit 5` o define `ATLAS_SEARX_PORT` para el menú. Se rotan las consultas de empresas sin web. Los buscadores configurados pueden recibir nombre, isla y actividad. Un resultado puede corresponder a un intermediario.
- `python -m atlas radar scan --file registro.csv --no-web` procesa un CSV local sin consultar la red. `python -m atlas radar list --limit 10` muestra resultados. `python -m atlas radar brief --limit 1` genera una pregunta. `python -m atlas radar watch` actualiza semanalmente mientras se ejecuta y recuerda cuándo tuvo éxito. Ctrl+C lo detiene.

## Notion es opcional

Solo **6** y **7** del menú acceden al CRM. Para usarlo, crea una [integración interna](https://developers.notion.com/guides/get-started/internal-integrations) con lectura y, si vas a crear fichas, inserción. Comparte únicamente la base correspondiente con ella. Necesitas el ID de la fuente de datos Companies y el token. Introduce el token en el campo oculto de la terminal de casa. Evita guardarlo en el proyecto o compartirlo por chat.

La fuente requiere Empresa (título), Uso (selección múltiple con Prospección), Etapa (selección con Por contactar), Sector y Notas (texto enriquecido). Las webs candidatas quedan en Notas. **6** compara nombres y propone altas. **7** muestra el lote, el destino y un código de confirmación válido 120 segundos. Intro cancela. Se usa la sesión local del propietario. La voz y el modelo carecen de permisos de escritura. No se envían mensajes comerciales.

Para la CLI, configura `ATLAS_NOTION_SOURCE` y `NOTION_TOKEN` en el entorno privado de la sesión. Usa `python -m atlas radar check` y luego `python -m atlas radar sync --limit 1` para revisar una única alta. Si se interrumpe una escritura, comprueba el CRM y ejecuta `python -m atlas radar reconcile`. Usa un único proceso de sincronización, una fuente y una carpeta de datos por CRM.

## Java opcional

El menú funciona con Python. Si prefieres generar el CSV con Java 17 y Maven, desde la raíz ejecuta

```powershell
mvn -f radar25/pom.xml clean package
java -jar radar25/target/radar25-0.1.0.jar
python -m atlas radar scan --java --file prospectos.csv
```

El módulo Spring Boot solo prepara el CSV. Para comprobar todo el núcleo Python ejecuta `python -m unittest discover -s tests -q`.
