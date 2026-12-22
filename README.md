# ATLAS Enterprise

**Radar25 Canarias** · Rotación automática por siete islas y cuatro sectores con datos abiertos. [Instalación, cobertura y límites](CASA.md#expansión-por-canarias).

**Informe diario a las 16:00 de Canarias** · Al activar el horario SIP se añade un intento diario independiente de los avisos urgentes. Di «informe de hoy» para consultarlo después. Radar25 investiga hasta ocho nombres al día con tres consultas por ficha.

**Búsqueda de webs** · [Activar Tavily Free](CASA.md#buscar-las-webs-de-todo-el-registro) en el instalador. Filtra los casos sin dominio localizado y confirma con cada negocio antes de ofrecer una web.

**Radar25 en la nube** · [Panel y simulador de rentabilidad](CASA.md#radar25). Entra en `/radar` o di «web», «competencia», «demanda» o «rentabilidad». Compara portadas candidatas por actividad y ajusta tus costes por proyecto.

**Instalación asistida desde el navegador** · [Guía de ATLAS.pyz](CASA.md). Sube un solo archivo a Oracle Cloud Shell y ejecuta `python3 ATLAS.pyz`. Puedes llamar a ATLAS por Linphone a cualquier hora y elegir avisos por relevancia sin cupo diario, con una hora de pausa entre intentos. Requiere cuentas de Oracle, Cloudflare y Linphone.

**Llamada al iPhone bloqueado** · [Instalación manual con Linphone, Asterisk y Oracle Cloud](SIP.md). Permite preparar una llamada saliente a una única cuenta SIP personal. La activación automática es opcional. Pendiente de prueba de extremo a extremo con proveedor, VM y teléfono reales.

ATLAS es una infraestructura local para investigar oportunidades de negocio, crear prototipos, preparar su promoción y medir resultados bajo el control del propietario. El núcleo registra trabajos y ATLAS Research convierte señales verificables de fuentes públicas en propuestas que el propietario puede revisar. [Hoja de ruta](ROADMAP.md) · [Progreso comprobado](PROGRESS.md)

## Hablar con ATLAS y buscar empresas

**iPhone con el PC apagado** · [Despliegue en Workers Free](NUBE.md). Safari permite interrumpir por voz o botón. «Para» silencia la respuesta y «cuelga» finaliza la sesión. También puedes usar [el modo local con Piper](LLAMADAS.md). El aviso opcional invita a abrir la sesión en Safari.

En Windows x64 puedes elegir **VOZ-ATLAS.cmd** para usar la voz española local DaveFX de Piper. Pide permiso para descargar los componentes en la carpeta del proyecto la primera vez. Pulsa **V** para oír una muestra y después **8** para conversar. [Configuración en casa](ARRANQUE.md)

En Windows abre **ATLAS.cmd** con Python 3.11 o posterior. En otros sistemas usa `python -m atlas desk`. Elige **1** para comprobar la voz, **2** para actualizar Radar25, **9** para comprobar Ollama y **8** para conversar por turnos. Prueba «ATLAS, dame el resumen», «candidatos», «web», «pregunta» y «salir».

[Guía de arranque, voz, búsqueda de webs y Notion](ARRANQUE.md) · [Módulo opcional Java y Spring Boot](radar25/)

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

## Equipos y perfiles

`python -m atlas hardware` detecta el sistema operativo, CPU, RAM total y disponible y las GPU NVIDIA con su VRAM. Windows usa la API de memoria del sistema. Linux y WSL leen la memoria visible del entorno, y ATLAS considera el límite de cgroup v2 cuando está disponible. Ollama y ATLAS deben ejecutarse en el mismo entorno. En WSL2 se usa el controlador NVIDIA del anfitrión Windows. [Guía de CUDA en WSL2](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)

| Perfil en el TOML | Equipo | Investigación y texto | Programación | Contexto inicial |
|---|---|---|---|---|
| `laptop` | Portátil, RTX 2050 de 4 GiB | `qwen2.5:1.5b` | `qwen2.5:1.5b` | 3072 |
| `desktop8` | Core i5-12400F, RTX 4060 Ti de 8 GiB | `qwen2.5:7b` | `qwen2.5-coder:7b` | 4096 |
| `desktop12` | Ryzen, RTX 4070 de 12 GiB | `qwen2.5:7b` | `qwen2.5-coder:7b` | 8192 |
| `cpu` | GPU NVIDIA no visible o de menos de 2500 MiB | `qwen2.5:1.5b` | `qwen2.5:1.5b` | 2048 |

`hardware_profile = "auto"` ajusta el perfil según la capacidad detectada al iniciar el proceso. Puedes fijar el perfil y personalizar los modelos de `generate`, `research` y `coding` en la tabla `[models]`. El ajuste legado `model` sigue sirviendo como modelo común. Las tareas nuevas siguen el perfil activo cuando se ejecutan. `--model MODELO` fija una tarea o un programa a un modelo específico. Usa `enqueue --purpose coding` para enrutar una solicitud de texto al modelo de programación. Reinicia el worker al cambiar su configuración.

ATLAS usa un turno de inferencia compartido por los procesos de la misma cuenta y entorno, incluso con distintos directorios de datos. Comprueba el tamaño de los pesos y estima el espacio para contexto, buffers y reservas antes de generar. Cuando falta RAM o VRAM disponible, conserva el trabajo pendiente con 30 segundos de espera y deja que se atiendan otros trabajos elegibles. Un modelo que excede la capacidad estimada del perfil se rechaza con un error. El perfil CPU solicita a Ollama que ejecute sin GPU. Las reservas son estimaciones, y Ollama decide la asignación efectiva. Usa una instancia dedicada con paralelismo uno. En equipos con varias GPU, selecciona el dispositivo de la instancia y comprueba la asignación antes de medir. Evita ejecutar ATLAS a la vez en Windows y en WSL para la misma GPU.

El portátil usa `keep_alive_seconds = 0`. Los sobremesas conservan un modelo durante 60 o 90 segundos respectivamente. Al cambiar de tarea, ATLAS descarga los demás modelos residentes de su instancia dedicada antes de solicitar el nuevo. Consulta [Ollama generate](https://docs.ollama.com/api/generate) y [modelos residentes](https://docs.ollama.com/api/ps).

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

En el portátil se comprobó la inferencia real con `qwen2.5:1.5b` Q4_K_M. Los perfiles de sobremesa son puntos de partida hasta que se puedan medir en esas máquinas.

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

## Business Discovery sin elegir un nicho

Desde PowerShell, en la raíz del repositorio:

```powershell
python -m atlas discovery run
python -m atlas work
python -m atlas discovery inbox
python -m atlas discovery report --limit 5
```

El primer ciclo contrasta hipótesis de afiliación, micro-SaaS, productos digitales, herramientas web, aplicaciones móviles, automatización empresarial, contenido monetizable y videojuegos independientes. Además rota consultas abiertas para extraer nuevas tareas de preguntas públicas y contrastarlas por separado. Un tema del catálogo sirve para construir búsquedas. Solo se convierte en propuesta cuando se documentan problemas y alternativas directamente relacionados.

ATLAS usa los endpoints públicos y gratuitos de cinco proveedores. Stack Exchange aporta preguntas sobre un problema. GitHub y WordPress.org aportan herramientas o sustitutos, y App Store e itch.io permiten comprobar que existen aplicaciones o juegos comparables. Los catálogos se usan como señal de oferta, y las publicaciones de un foro solo como problemas reportados. ATLAS guarda la consulta, la URL, el editor, la fecha disponible, un extracto mínimo y el hash de la respuesta. Busca conceptos concretos en cada evidencia, rechaza coincidencias indirectas y duplicadas, y distingue antigüedad y tipo de fuente. [Stack Exchange](https://api.stackexchange.com/docs/advanced-search) · [GitHub](https://docs.github.com/en/rest/search/search?apiVersion=2022-11-28) · [WordPress.org](https://developer.wordpress.org/reference/functions/plugins_api/) · [App Store](https://performance-partners.apple.com/search-api) · [itch.io](https://itch.io/updates/rss-feeds-for-browsing-games)

La prioridad ordena revisiones. Combina hasta 40 puntos por señales de problema, 15 por señales recientes, 30 por catálogos con alternativas directas y 15 por alternativas pertinentes. Cada ficha distingue hipótesis de hechos, cubre demanda, competencia, público, monetización, inversión, costes, riesgos, escala y automatización, y propone una prueba privada con una métrica y señal comercial. Al enriquecer con Ollama, el modelo comenta como máximo una ficha nueva por ciclo. Si no alcanza la memoria, la investigación y la bandeja siguen funcionando con las fichas apoyadas en fuentes y el motivo queda registrado. `--without-model` omite ese complemento.

```powershell
python -m atlas discovery show csv-merge
python -m atlas discovery show csv-merge --json
python -m atlas discovery archive
python -m atlas discovery schedule --every-hours 24
python -m atlas work --watch
```

La base persiste los descartes automáticos durante 14 días. Cuando falla un proveedor se registra una búsqueda incompleta y se espera antes de reintentar. Las propuestas pendientes, autorizadas o rechazadas por el propietario conservan su historial y se saltan en los siguientes ciclos. El planificador guarda su frecuencia en UTC y sigue funcionando después de reiniciar el worker. `discovery pause` pausa el programa y gaming detiene nuevas tareas y espera a un punto seguro entre búsquedas.

Los escenarios «sin ventas», «validación» y «escala» son condicionales. En una ficha nueva quedan desconocidos la inversión inicial, el coste fijo, el coste variable y los ingresos unitarios hasta que existan supuestos explícitos. El presupuesto propuesto para probar en privado es cero gasto externo, con un tope de trabajo de dos horas, por comprobar. Para calcular escenarios, crea un TOML local con `basis` para el origen de los datos. Añade solo los valores que puedas respaldar, entre `unit_revenue`, `unit_cost`, `monthly_fixed`, `upfront`, `validation_units` y `scale_units`. Ejecuta `python -m atlas discovery economics csv-merge datos.toml`. Cambiar los supuestos invalida los permisos pendientes que se basaban en la ficha previa.

Para registrar una decisión del propietario:

```powershell
python -m atlas discovery request csv-merge nombre-del-piloto
python -m atlas discovery approve ID_DEVUELTO --digest HASH_DEVUELTO
# Alternativamente, desde la bandeja de pendientes:
python -m atlas discovery reject csv-merge --reason "La alternativa existente resuelve el problema"
```

La aprobación actual abre una validación privada. La bandeja persistente `ProposalInbox` expone identificador, versión de la ficha, puntuación, solicitud y confirmación. La futura aplicación de voz o móvil podrá transportar ese contrato una vez autenticado el propietario. La ejecución de construcción y de publicación requerirá acciones separadas.

## Gaming y recuperación

```sh
python -m atlas gaming on
python -m atlas status
nvidia-smi
python -m atlas gaming off
python -m atlas work
```

`gaming on` registra la pausa antes de intentar obtener el bloqueo del worker. La pausa se guarda en la base activa y se comunica a las otras bases de la misma cuenta y entorno. Si hay una inferencia en curso, deja que termine y repite `gaming on` para comprobar la descarga. El resultado `atlas_models_unloaded: true` indica que la instancia dedicada dejó de listar modelos residentes. Comprueba el efecto en VRAM con `nvidia-smi`. Los trabajos pendientes conservan sus identificadores. Si se detiene el worker en medio de una generación, se recupera la tarea completa al reanudar. Las generaciones parciales se vuelven a calcular.

Guarda una copia con `python -m atlas backup copia-atlas.sqlite3`. Para probar la restauración, copia el archivo a un directorio nuevo como `atlas.sqlite3`, configura `data_dir` hacia ese directorio y verifica `status`, `jobs`, `memory` y `audit`. Conserva las copias con los mismos permisos que la BD.

## Migrar a otro ordenador

1. Detén el worker de origen para que el punto de corte quede claro. Si hay una tarea activa, deja que termine o conserva su captura para recuperación. Ejecuta `python -m atlas backup copia-atlas.sqlite3` con el mismo `--config` que usaba el worker. SQLite copia de forma consistente las tareas, memoria, evidencias, programas, proyectos y auditoría.
2. Clona el repositorio en el equipo de destino. Copia por un canal privado `copia-atlas.sqlite3`, el TOML local y los artefactos de proyecto que existan fuera de la base. Deja los tres fuera de Git. Coloca la copia como `atlas.sqlite3` dentro de un directorio de datos nuevo. Conserva la copia original para recuperación.
3. Ajusta `data_dir` en el TOML si cambió la ruta y deja `hardware_profile = "auto"` para usar el perfil del destino. Retira los valores de modelo y contexto fijados para el equipo anterior si quieres heredar los nuevos. `python -m atlas hardware` muestra el perfil efectivo. En WSL, guarda la base en el sistema de archivos de la distribución. Instala o copia solo los modelos elegidos para ese equipo y comprueba `python -m atlas doctor`.
4. Verifica `status`, `jobs PROYECTO`, `memory PROYECTO`, `research projects`, `research schedules` y `audit` desde el destino. Si una tarea antigua sigue fijada a un modelo del origen, ejecuta `python -m atlas follow-profile PROYECTO` antes de iniciar el worker. Conserva sus identificadores y actualiza las tareas pendientes y programas de ese proyecto. Los resultados históricos conservan su modelo. Si el origen quedó pausado, ejecuta `gaming off` en el destino cuando quieras trabajar.
5. Inicia `python -m atlas work --watch` en el destino. Mantén detenido el worker del origen si ambas bases representan la misma cuenta y cartera para evitar ejecutar el mismo período en los dos equipos.

## Comparar modelos en el sobremesa

Haz esta prueba en la RTX 4060 Ti cuando esté disponible. Comprueba primero la RAM real con `python -m atlas hardware`. Descarga manualmente los tres candidatos en ese sobremesa. Los tamaños publicados son los de los pesos, y la carga efectiva añade caché y buffers. [Qwen3 8B, 5,2 GB](https://ollama.com/library/qwen3:8b) · [Qwen2.5 7B, 4,7 GB](https://ollama.com/library/qwen2.5:7b) · [Qwen2.5 Coder 7B, 4,7 GB](https://ollama.com/library/qwen2.5-coder:7b)

```sh
ollama pull qwen3:8b
ollama pull qwen2.5:7b
ollama pull qwen2.5-coder:7b
python -m atlas init
python -m atlas benchmark --trials 3 --output data/benchmark-4060ti.json
```

En `desktop8`, esos son los tres modelos predeterminados del benchmark. En el resto de perfiles se mide el modelo de investigación, y puedes repetir `--model` para elegir otros modelos ya instalados. Usa el mismo contexto al comparar equipos y anota qué más estaba ejecutándose. El informe guarda latencia, tiempo de carga, tokens por segundo, VRAM pico muestreada y RAM disponible mínima del sistema. La prueba de investigación usa evidencias sintéticas y comprueba referencias y campos. Revisa manualmente si la hipótesis se desprende de las evidencias. La prueba de programación evalúa cinco casos de una función aritmética mediante su árbol sintáctico, sin ejecutar código generado. Si faltan recursos, el informe registra el bloqueo sin producir una medición de inferencia.

La voz local por turnos es el primer paso de la fase 3. El canal móvil, la creación de prototipos, la publicación y la medición siguen en la [hoja de ruta](ROADMAP.md).
