# ATLAS Enterprise

ATLAS es una infraestructura local para investigar oportunidades de negocio, crear prototipos, preparar su promoción y medir resultados bajo el control del propietario. La fase 1 incorpora el núcleo que ejecutará esos módulos. [Hoja de ruta](ROADMAP.md) · [Progreso comprobado](PROGRESS.md)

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

```sh
python -m atlas doctor
python -m atlas enqueue piloto "Responde con dos frases en español sobre el almacenamiento local." --key prueba-01
python -m atlas work
python -m atlas jobs piloto
```

`doctor` consulta la versión, el inventario y los modelos residentes. Un resultado válido termina en `done` y guarda el texto y el digest del modelo. `work` procesa una tarea. `work --watch` mantiene la cola activa en primer plano y descansa cuando está vacía o pausada. Los fallos devuelven un estado explícito. Una inferencia interrumpida por cierre del proceso se vuelve a iniciar desde su entrada durable, hasta dos intentos totales. La memoria confirmada se consulta por proyecto y está disponible para futuros módulos. Esta versión ejecuta cada solicitud de texto de forma independiente.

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

La investigación, la voz, el móvil, la creación de prototipos, la publicación y la medición se incorporan según la [hoja de ruta](ROADMAP.md).
