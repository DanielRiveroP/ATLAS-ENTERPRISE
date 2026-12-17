# ATLAS Enterprise

ATLAS es una infraestructura local para investigar oportunidades de negocio, crear prototipos, preparar su promoción y medir resultados bajo el control del propietario. El núcleo registra trabajos y ATLAS Research convierte señales verificables de fuentes públicas en propuestas que el propietario puede revisar. [Hoja de ruta](ROADMAP.md) · [Progreso comprobado](PROGRESS.md)

## Comprobar el núcleo

Requiere CPython 3.11 o posterior con SQLite 3.37 o posterior y Git para el control de versiones. Desde la raíz del repositorio:

```sh
python -m unittest discover -s tests -v
python -m atlas init
python -m atlas remember piloto "Dato confirmado por el propietario"
python -m atlas memory piloto
python -m atlas status
python -m atlas audit
```

En WSL2, CachyOS y otros Linux usa `python3` si esa es la entrada disponible. En WSL2 guarda el repositorio y la base en el sistema de archivos de la distribución, por ejemplo bajo `~/proyectos`. En cualquier SO, usa un directorio de datos privado bajo tu cuenta y una única instancia de ATLAS por directorio. La CLI hereda la identidad y los permisos del sistema operativo. Las etiquetas de proyecto separan consultas y claves de tareas para un único propietario. La BD guarda texto y resultados en claro. Mantén fuera de ella credenciales y material sensible.

El archivo opcional `atlas.local.toml` se puede crear a partir de `atlas.example.toml`. Las rutas de datos relativas se resuelven desde el archivo de configuración. También puedes pasar `--config ruta.toml` antes del subcomando.

## Validación con un modelo local

Esta prueba requiere tener Ollama disponible en el mismo SO que ATLAS. En Linux, configura y arranca Ollama en una terminal:

```sh
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 ollama serve
```

En PowerShell, usa `$env:OLLAMA_NO_CLOUD = '1'` y las demás variables con la misma sintaxis antes de iniciar `ollama serve`. Comprueba en el log de Ollama que el modo sin nube está activo. Mantén la instancia dedicada a ATLAS y su API en `127.0.0.1`. Prepara previamente el modelo configurado con `ollama pull qwen2.5:1.5b`. Para la prueba sin Internet, conserva la conectividad por loopback y desactiva solo la salida a Internet durante la comprobación, si tienes autorización sobre ese entorno.

Si usas la instalación portátil preparada en Windows y reinicias el equipo, puedes volver a iniciarla desde la raíz del repositorio en una terminal PowerShell.

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
$env:OLLAMA_MODELS = Join-Path (Get-Location) 'data\runtime\models'
& .\data\runtime\ollama-v0.40.23\ollama.exe serve
```

Perfil que se probó en el host accesible de 4 GiB. `qwen2.5:1.5b` Q4_K_M permite comprobar el flujo completo. Para la RTX 4070 de 12 GiB, el candidato es `qwen2.5:7b-instruct-q4_K_M`, publicado también como `qwen2.5:7b`. Configura esa última etiqueta y empieza con `context_tokens = 4096` y `output_tokens = 512`. Comprueba en ese equipo la VRAM pico, el digest, la latencia y la calidad de las fichas antes de adoptarlo. [Ficha oficial de Qwen 2.5 7B](https://ollama.com/library/qwen2.5:7b-instruct-q4_K_M)

```sh
python -m atlas doctor
python -m atlas enqueue piloto "Responde con dos frases en español sobre el almacenamiento local." --key prueba-01
python -m atlas work
python -m atlas jobs piloto
```

`doctor` consulta la versión, el inventario y los modelos residentes. Un resultado válido termina en `done` y guarda el texto y el digest del modelo. `work` procesa una tarea. `work --watch` mantiene la cola activa en primer plano y descansa cuando está vacía o pausada. Los fallos devuelven un estado explícito. Una inferencia interrumpida por cierre del proceso se vuelve a iniciar desde su entrada durable, hasta dos intentos totales. La memoria confirmada se consulta por proyecto y está disponible para futuros módulos. Esta versión ejecuta cada solicitud de texto de forma independiente.

## ATLAS Research

Empieza con un tema y términos concretos. Los cuatro RSS públicos proceden de BOE (contratación y ayudas), INE (novedades estadísticas) y CNMC (regulación y competencia). Los términos se aplican localmente a las entradas y sus extractos. El worker consulta estas URL fijas por HTTPS mediante GET sin credenciales, proxies ni redirecciones, y conserva URL, editor, fecha publicada si consta, fecha de consulta, extracto y hash. Los enlaces de los artículos son referencias para la revisión y el worker no los sigue. Una nota del editor, una licitación y una estadística tienen distinto valor comercial. [RSS de BOE](https://www.boe.es/rss/) · [RSS del INE](https://www.ine.es/dyngs/AYU/index.htm?cid=1303) · [RSS del blog de la CNMC](https://blog.cnmc.es/suscripcion/)

```sh
python -m atlas research run software-publico "Alertas de licitaciones de software para pymes" --term licencias --term software --term "portal web"
python -m atlas work
python -m atlas research rank software-publico
python -m atlas research show ID_DE_LA_TAREA
```

La ficha guarda observaciones de los editores y las hipótesis del modelo en campos distintos. El análisis cubre demanda, alternativas, inversión, monetización, riesgos y automatización, y propone una prueba privada. Los importes, demanda cuantitativa, ingresos y beneficio quedan como `null` mientras falten datos verificables. Una ficha inválida deja intactas las evidencias. Si faltan coincidencias, el resultado es `no_signals`. Si fallan todos los canales, es `sources_unavailable`.

El ranking ordena la prioridad de investigar, con hasta 60 puntos por editores distintos y fechados, 25 por señales deduplicadas y 15 por cobertura de términos. Solo cuenta las señales que comparten términos con la observación citada por la propuesta. Con menos de tres editores relacionados, o si falta una prueba concreta, la ficha queda en `explorar` o `contrastar`. `revisar_validacion` indica que se puede revisar un experimento, con el mismo requisito de aprobación del propietario. Ninguna puntuación representa demanda demostrada o retorno esperado.

```sh
python -m atlas research schedule software-publico "Alertas de licitaciones de software para pymes" --term licencias --term software --term "portal web" --every-hours 24
python -m atlas work --watch
```

La primera ejecución queda habilitada de inmediato. El intervalo se guarda en UTC y sigue vigente al reiniciar ATLAS. Si el equipo se apaga, las ventanas perdidas se consolidan en una ejecución cuando vuelve el worker. `research schedules` lista los programas. `research pause software-publico` pausa el programa y conserva lo que ya está en cola. `work --watch` debe estar activo para ejecutar tareas en segundo plano desde esa terminal. El modo gaming suspende también la investigación.

Para autorizar una validación privada, revisa la ficha y ejecuta estos comandos con los valores devueltos por ATLAS.

```sh
python -m atlas research request ID_DE_LA_OPORTUNIDAD nombre-del-proyecto
python -m atlas research approve ID_DE_LA_AUTORIZACION --digest HASH_DEVUELTO
python -m atlas research projects
```

Se requiere acceso a la CLI del propietario. La aprobación caduca en 15 minutos, vincula el hash de la ficha y el proyecto exactos y se consume una vez. Crea un registro de proyecto privado en estado de validación, con coste externo cero. Crear un prototipo, contactar a terceros y publicar serán operaciones separadas.

## Gaming y recuperación

```sh
python -m atlas gaming on
python -m atlas status
nvidia-smi
python -m atlas gaming off
python -m atlas work
```

`gaming on` registra la pausa antes de intentar obtener el bloqueo del worker. Si hay una inferencia en curso, deja que termine y repite `gaming on` para comprobar la descarga. El resultado `atlas_models_unloaded: true` indica que Ollama dejó de listar como residentes los modelos de ATLAS. Comprueba el efecto en VRAM con `nvidia-smi`. Los trabajos pendientes conservan sus identificadores. Si se detiene el worker en medio de una generación, se recupera la tarea completa al reanudar. Las generaciones parciales se vuelven a calcular.

Guarda una copia con `python -m atlas backup copia-atlas.sqlite3`. Para probar la restauración, copia el archivo a un directorio nuevo como `atlas.sqlite3`, configura `data_dir` hacia ese directorio y verifica `status`, `jobs`, `memory` y `audit`. Conserva las copias con los mismos permisos que la BD.

La voz, el móvil, la creación de prototipos, la publicación y la medición se incorporan según la [hoja de ruta](ROADMAP.md).
