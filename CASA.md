# ATLAS en un archivo

El asistente ATLAS.pyz está pensado para una cuenta personal nueva en [Oracle Cloud Shell](https://docs.oracle.com/en-us/iaas/Content/API/Concepts/devcloudshellgettingstarted.htm). Se ejecuta en el navegador. El archivo incluye el Worker, el código del teléfono y los scripts de preparación. No tienes que instalar Python, Git ni una centralita en el ordenador. Para compilar el archivo desde el repositorio si lo necesitas usa `python deploy/build.py` y recoge `data/ATLAS.pyz`.

## Lo que debes tener a mano

1. **Linphone** en tu iPhone, con notificaciones y micrófono permitidos. Crea manualmente dos cuentas individuales de [sip.linphone.org](https://www.linphone.org/en/getting-started/), una para ti y otra para el emisor ATLAS. Usa nombres distintos de 3 a 63 caracteres, en minúsculas, que empiecen por una letra. Ten a mano solo la contraseña SIP del emisor. Se admiten de 8 a 128 caracteres, letras inglesas, números y los signos `. _ ! @ % + = -`.
2. **Cloudflare Workers Free**. En la cuenta de [Cloudflare](https://dash.cloudflare.com/) copia el ID de la cuenta. Crea un token API personalizado para esa cuenta con Workers Scripts Edit, Workers KV Storage Edit y Workers AI Read. El asistente crea un Worker y un espacio KV nuevos. Si no tienes subdominio workers.dev, intentará registrarlo. No necesita tu contraseña principal, una API key global ni acceso al DNS. Si ya tenías una copia manual, evita duplicar los disparadores y comprueba el consumo de la cuenta antes de continuar.
3. **Oracle Cloud Free Tier**. Usa una cuenta propia nueva sin otros recursos, en la región principal. Oracle puede exigir tarjeta y comprobaciones de identidad. Verifica antes las [cuotas Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) y las de [Workers AI](https://developers.cloudflare.com/workers-ai/platform/pricing/). El código no cambia a planes de pago. No puede verificar tu factura, descuentos, créditos, cuotas de otras regiones o compartimentos ni garantizar disponibilidad o coste. No continúes si las dos cuentas no están en plan gratuito o no hay cuota suficiente.

## Ejecución en casa

1. En la consola de Oracle entra en la región principal y abre **Cloud Shell** desde el icono de terminal. Elige la [red pública](https://docs.oracle.com/en-us/iaas/Content/API/Concepts/cloudshellintro_topic-Cloud_Shell_Networking.htm) para que la sesión alcance Cloudflare y la máquina. Si tu cuenta no permite esa red, el administrador debe habilitar el acceso. El instalador consulta checkip.amazonaws.com para limitar el acceso de administración a la IP de salida de esa sesión.
2. En el menú de Cloud Shell selecciona **Upload** y sube **ATLAS.pyz** a la carpeta inicial. En esa misma terminal ejecuta una sola línea.

```sh
python3 ATLAS.pyz
```

3. Introduce los datos que te pide la terminal. Las claves ocultas no se ven al escribir. Pulsa **Intro** para avisos por relevancia sin cupo diario. Usa **0** para pausarlos o introduce un tope propio. Revisa los recursos y confirma con el código que aparecerá en pantalla. El instalador usa las credenciales temporales de Cloud Shell. No pegues secretos en el chat ni en los comandos.
4. Mantén abierta la pestaña mientras se prepara la red, la VM, Cloudflare, Asterisk, el cortafuegos de audio y la voz Piper. La primera vez puede tardar varios minutos. Elige **1** y confirma el destino. Bloquea el iPhone y contesta. Prueba «la promoción», «para» y «cuelga». Si te escucha y responde, confirma la prueba y el horario. El botón del volante depende del equipo. Compruébalo con el vehículo estacionado.
5. Cierra el menú con **0**. Tras la configuración puedes apagar el PC. Puedes revocar el token de despliegue de Cloudflare después de verificar el servicio. ATLAS genera una clave separada para las consultas de la VM al Worker.

## Llamar a ATLAS a cualquier hora

Guarda en Linphone la cuenta del emisor con el nombre ATLAS y su dirección SIP completa, por ejemplo `sip:miatlas@sip.linphone.org`. Desde tu cuenta del iPhone llama a ese contacto por Internet. La respuesta inicial será «Aquí Atlas. Te escucho». Prueba «dame el resumen», «la promoción» y «cuelga». La entrada está disponible fuera del horario de avisos y aunque pauses las salientes. Solo admite una conversación simultánea. Prueba la ruta del audio con el coche estacionado. El inicio por Siri y los controles del volante dependen de la app y del coche.

El servidor acepta la ruta de registro de Asterisk y filtra por usuario y dominio SIP. La identidad declarada en señalización no sustituye una autenticación fuerte. No uses la llamada para secretos o para autorizar acciones. Se requiere que Linphone conserve el parámetro line y entregue la invitación por el registro TLS activo. Si no entra, comprueba el registro, el perfil de cifrado y el estado de atlas-incoming.service. No abras puertos adicionales. Si ya tenías una VM de una versión anterior, volver a abrir el menú no migra automáticamente los componentes instalados.

## Modificar o pausar

En la misma cuenta vuelve a ejecutar `python3 ATLAS.pyz`. La opción **1** pide otra llamada de prueba. **2** cambia el límite de avisos y **3** los detiene. **4** comprueba el registro, el Worker y la síntesis. Si cambió la IP de Cloud Shell, el asistente pide autorización para actualizar la regla SSH de su propia red. La comprobación de SSH usa la clave de la VM obtenida desde la consola de Oracle.

La programación revisa el registro cada hora de 9 a 19 UTC. El modelo evalúa hasta ocho fichas por ciclo. Da prioridad a cambios y altas pendientes de evaluar. La primera carga sirve de referencia y se evalúa sin llamadas. Si una evaluación falla, se reintenta en otro ciclo. Se conserva mientras no cambien las actividades o referencias. Para consultar el resultado di «resumen», «mejor oportunidad», «evaluación» o «¿por qué me llamas?».

El modelo recibe un índice, actividades actuales y anteriores, número de referencias y tipo de cambio. No recibe el nombre comercial para puntuar. Evalúa el encaje con reservas, liquidaciones, disponibilidad o promoción, el interés del cambio y la utilidad de hablar hoy. Propone llamar, guardar o descartar. Solo una recomendación de llamar con 80 puntos o más sobre 100 puede generar una llamada. Si hay varias, elige la mejor del ciclo. La nota expresa prioridad para investigar. No mide rentabilidad, ventas, intención de compra ni calidad de la web. El modelo no marca ni selecciona el teléfono.

Entre las 10 y las 20 de Canarias la VM consulta cada 15 minutos el lote relevante más reciente del día. No repite un lote ya marcado, deja una hora entre intentos y evita llamadas simultáneas. Una actualización fuera de horario puede quedar sin llamada. No se repiten llamadas perdidas. Las pruebas manuales quedan fuera del límite.

Las llamadas SIP activas no tienen un corte por duración en ATLAS. Di «cuelga» o termina desde Linphone. Tras tres minutos de silencio ATLAS pregunta si sigues ahí y espera un minuto más. Las respuestas y el tiempo de procesamiento no cuentan como silencio. El contexto conserva los últimos ocho turnos con longitud limitada. La conversación puede interrumpirse si falla la cobertura, el proveedor o la cuota gratuita de IA, compartida entre evaluación, voz y conversación.

## Radar25

### Buscar las webs de todo el registro

Crea una clave personal en [Tavily Free](https://app.tavily.com/) sin activar pago por uso. Introdúcela cuando el instalador la solicite o al actualizar con la opción 6. Si pulsas Intro, se desactiva la búsqueda general y queda disponible el directorio inicial. El instalador envía la clave como secreto del Worker y no la guarda en el archivo de estado. Para instalaciones manuales, configura el secreto `TAVILY_KEY`.

Cada ciclo programado envía a Tavily hasta ocho consultas básicas con nombres comerciales públicos, Tenerife y, en el segundo intento, la actividad. Prioriza la primera pasada de todo el registro y contrasta los casos sin dominio candidato. Reserva hasta 800 consultas al mes por instalación, incluidos intentos fallidos. El límite usa KV y presupone un solo programador. No actives facturación ni uses otras aplicaciones con la misma cuota. [Precios y créditos](https://docs.tavily.com/documentation/api-credits).

Consulta el avance en /radar. Para prospectar, filtra por «Solo redes encontradas» o «Web no localizada». Pregunta «¿Tenéis web propia o gestionáis las reservas por redes y teléfono?». Marca la confirmación personal dentro de la ficha y pulsa Guardar. Puedes preguntar por voz «empresas sin web». No se contacta a terceros automáticamente.

La coincidencia de nombre, dominio y ubicación en los resultados es aproximada. Puede omitir marcas distintas, confundir homónimos o incluir directorios. Los enlaces son externos. Las señales de los extractos se muestran aparte de las portadas leídas directamente. Las búsquedas se renuevan tras 30 días. Una incidencia del proveedor queda pendiente. Si aparece HTTP 401 o 429 revisa la clave o la cuota.

En una instalación nueva ya viene incluido. Si utilizaste una versión anterior del asistente, sube el archivo actualizado a la misma cuenta y ejecuta `python3 ATLAS.pyz`. La opción **6** sustituye el Worker y su horario, mantiene la clave y reutiliza KV. Requiere el token de Cloudflare. Antes copia los ajustes manuales que quieras restaurar. La opción **5** muestra la URL de `/radar` y permite consultar la clave privada. Evita compartir la pantalla o el historial de la terminal. La página guarda la clave en el navegador hasta que pulses Salir.

1. Selecciona una empresa. La prioridad de la IA indica a quién investigar. El panel compara otros nombres registrados por actividad en Tenerife. Las categorías pueden solaparse. Contrasta también las alternativas de software enlazadas.
2. Verifica la web candidata. La lectura directa de portadas parte de 19 dominios asociados por nombre. Para ampliarla configura en el Worker la variable de texto `ATLAS_SITES` con un objeto JSON como `{"Nombre comercial":"www.example.org"}`. Solo usa dominios públicos confirmados. Cada ciclo programado revisa hasta dos portadas HTTPS tras consultar robots.txt. Lee hasta 240 KB, sin ejecutar JavaScript ni seguir redirecciones. Repite a los siete días o a los dos si falló. Una web sin lectura queda pendiente.
3. Contrasta el último mes común de viajeros hoteleros de Tenerife con el mismo mes del año anterior en la [tabla 2039 del INE](https://ine.es/jaxiT3/Tabla.htm?t=2039). El Worker consulta una vez al día y conserva el último dato válido con su fecha. Esto no mide las reservas de una empresa ni su intención de compra.
4. Elige un servicio y ajusta precio, horas, costes e interés tras entrevistar al negocio. Cambiar de servicio carga ejemplos para precio, horas y gastos directos. El resultado si vendes resta entrega y captación. El valor esperado multiplica el margen de entrega por tu probabilidad de cierre y resta el coste de captación de cada intento. Deja el porcentaje vacío si lo desconoces. Impuestos y costes fijos quedan fuera.
5. Guarda antes de cambiar de empresa. KV conserva tus supuestos y puede tardar en propagarlos. La IA recibe señales resumidas y supuestos en los ciclos de evaluación. Un rechazo, un resultado al vender no positivo o un valor esperado no positivo bloquean el aviso. Una petición de presupuesto puede motivar una nueva evaluación prioritaria. Prueba «web», «competencia», «demanda» y «¿cuánto ganaría?» en la conversación.

## Límites, privacidad y recuperación

- La red de la VM permite SSH desde la IP de salida de Cloud Shell y UDP 10000–10009 para audio. La VM A1 Flex usa 1 OCPU, 4 GB de RAM, IPv4 pública y 50 GB de disco. Oracle puede no tener capacidad o retirar máquinas ociosas. Si no hay A1 disponible, el instalador no busca una alternativa de pago.
- El audio pasa por Linphone, la VM y Cloudflare para entender tus frases. La voz se genera en la VM. El servicio solo está diseñado para llamar al propietario. No autoriza compras ni acciones en Notion. El token de despliegue y la contraseña SIP no se guardan en Cloud Shell por el asistente. La VM necesita la contraseña SIP y la clave privada de aplicación en ficheros de acceso restringido. Cloud Shell conserva la clave SSH, la clave de aplicación y los identificadores en `~/.atlas-casa`. No compartas esa carpeta.
- Si se corta el proceso, vuelve a ejecutar el mismo archivo en la misma cuenta. Reutiliza los identificadores guardados. Si la VM quedó a medio configurar o una API no confirmó la creación, comprueba los recursos antes de reintentar. No borres la carpeta de estado. No se eliminan recursos automáticamente. Una instalación parcial que ya tenga Asterisk puede requerir revisión manual. Consulta [SIP.md](SIP.md) para diagnóstico y [NUBE.md](NUBE.md) para la configuración manual del Worker.
- Pausar detiene las llamadas automáticas. Para retirar todo el piloto, desactiva además los cron de Cloudflare, elimina el Worker y su KV, termina solo la VM de este piloto incluyendo su volumen de arranque y retira su red dedicada en Oracle. Identifica los recursos por el nombre aleatorio atlas- que aparece al confirmar. Conserva los demás recursos.
- Piloto pendiente de validación real de las API, la imagen de Ubuntu, Linphone y el iPhone. Puedes comprobar que el paquete abre sin conectarte a proveedores con `python3 ATLAS.pyz --comprobar`. No confirma que haya capacidad ni valida credenciales.
