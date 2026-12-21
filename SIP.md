# Llamada de ATLAS al iPhone bloqueado

Estos pasos son la ruta manual con un intento automático diario predeterminado. Para llamar a ATLAS desde el iPhone y usar el modo por relevancia sin cupo, consulta [CASA.md](CASA.md). Elige una de las dos rutas.

**Piloto personal por Internet.** La parte de código está preparada. El registro con Linphone, la ruta de audio de la VM, el iPhone bloqueado y el coche requieren una prueba real. Empieza por el paso 1 antes de dedicar tiempo a la nube.

## 1. Comprobar el iPhone sin montar todavía la VM

- Instala [Linphone](https://www.linphone.org/en/getting-started/) en el iPhone. Crea manualmente una cuenta individual del dominio **sip.linphone.org**, permite micrófono y notificaciones y comprueba la integración de llamadas en iOS. Los avisos en segundo plano de Linphone requieren una cuenta propia del servicio. [FAQ de Linphone](https://www.linphone.org/en/faq/) · [PushKit y CallKit](https://www.linphone.org/en/news/linphone-4-3-for-ios-and-android/).
- Crea manualmente otra cuenta personal para el emisor ATLAS. Usa identificadores distintos, de 3 a 63 caracteres, que empiecen por una letra minúscula. Guarda su contraseña SIP en el gestor de contraseñas. No compartas cuentas ni uses este piloto para llamar a clientes. [Condiciones](https://www.linphone.org/en/terms-of-use/).
- Añade la dirección de la segunda cuenta a tus contactos como **ATLAS**. Desde Linphone en otro dispositivo personal llama a la dirección SIP del iPhone. Bloquea antes la pantalla, sin forzar el cierre de la app. Prueba primero por Wi-Fi y luego por datos. Confirma la pantalla de llamada, contesta y escucha el audio. Repite con el coche estacionado. Si este paso falla, soluciona permisos, modo Concentración y recepción en Linphone antes de seguir. Cierra la sesión del emisor de prueba antes de usarlo en Asterisk.

## 2. Activar el cerebro de ATLAS

Sigue [NUBE.md](NUBE.md) con el archivo **ATLAS-Nube.txt de esta versión**. Si ya tenías el Worker, vuelve a desplegar su código para añadir la ruta autenticada /pending. Mantén RADAR, AI, ATLAS_KEY y el disparador diario `0 11 * * *` en UTC. TOPIC y ntfy son opcionales. Omite TOPIC si solo quieres llamadas.

- El Worker usa la primera actualización programada como referencia y marca los lotes que cumplan el criterio de relevancia. La VM consulta fecha e identificador y llama a una dirección fija. No habrá llamadas automáticas sin novedades.
- La voz del iPhone viaja por Linphone y Asterisk hasta la VM. Las frases se envían a Cloudflare para transcripción e IA. Piper en la VM genera la respuesta. Esta ruta no depende del navegador ni de un ordenador en casa. No usa números de teléfono, WhatsApp, Notion ni herramientas de publicación. La calidad del canal de telefonía de 8 kHz será inferior a la de la voz local. No compartas datos sensibles. El proveedor puede conservar metadatos de llamada y el servidor puede registrar eventos de telefonía.
- Mantén [Workers Free](https://developers.cloudflare.com/workers-ai/platform/pricing/). La cuota diaria es limitada. Sin cuota, el diálogo puede interrumpirse.

## 3. Crear una VM gratuita y dedicada

Usa [Oracle Cloud Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) en tu región principal. Selecciona **Ubuntu Server 24.04 ARM64, VM.Standard.A1.Flex, 1 OCPU, 4 GB de RAM, volumen de arranque de unos 50 GB e IPv4 pública**. Comprueba el total de recursos de toda la cuenta, la etiqueta Always Free y el coste estimado de 0 antes de crearla. No uses créditos temporales como garantía de gratuidad ni pases a un plan de pago. Si no queda capacidad gratuita, detente. [Oracle puede pedir tarjeta para verificar la cuenta](https://www.oracle.com/cloud/free/faq/) o recuperar una instancia ociosa.

Utiliza una VM nueva solo para ATLAS. La preparación instala paquetes y configura Asterisk. Usa una clave SSH y limita el puerto TCP 22 a tu IP. Mantén cerrados al exterior 5060, 5061, 19092, 5038 y 8088. La señalización SIP sale de la VM por TLS. Necesitas salida HTTPS, DNS y TCP 5061, y tráfico UDP para el audio. Para recibir SRTP configura el rango UDP 10000–10009 en la lista de seguridad del VCN y en el cortafuegos de la VM. Restringe el origen a los relés de medios aplicables si los conoces. No desactives el cortafuegos. Si necesitas una regla local temporal en Ubuntu con iptables, prueba en esta VM dedicada con

```sh
sudo iptables -I INPUT 1 -p udp --dport 10000:10009 -j ACCEPT
```

La regla permite ese rango desde cualquier IP. Si no es necesaria o abandonas la prueba, retírala también de la lista del VCN y usa `sudo iptables -D INPUT -p udp --dport 10000:10009 -j ACCEPT`. Las reglas temporales no garantizan funcionamiento tras reiniciar. Comprueba ambas capas antes de usar el servicio de forma habitual.

## 4. Preparación en la VM, nunca en el PC del trabajo

Desde casa entra en la máquina por SSH. Sustituye la ruta de la clave y la dirección pública.

```powershell
ssh -i "C:\ruta\clave.key" ubuntu@IP_PUBLICA
```

En la sesión de Ubuntu ejecuta

```sh
sudo apt-get update
sudo apt-get install -y git
git clone --depth 1 https://github.com/DanielRiveroP/ATLAS-ENTERPRISE.git
cd ATLAS-ENTERPRISE
sudo python3 sip/prepare.py
```

Lee la confirmación y escribe INSTALAR solo en la VM nueva. Introduce el host workers.dev de tu Worker, ATLAS_KEY, el usuario del iPhone, el de ATLAS, la contraseña SIP del emisor y la IPv4 pública. Los usuarios se escriben sin @sip.linphone.org. No pongas las claves en Git, mensajes ni argumentos. El asistente escribe /etc/atlas-sip.json y /etc/asterisk/pjsip.conf con permisos restringidos. La VM almacena en claro las credenciales necesarias. La configuración requiere una contraseña SIP de entre 8 y 128 caracteres de este conjunto: letras inglesas, dígitos y . _ ! @ % + = -. No hace falta la contraseña del receptor.

El instalador rechaza instalaciones existentes y valida la presencia de los módulos del paquete Ubuntu. Ante una instalación parcial revisa el mensaje en lugar de repetirla a ciegas. Puedes descartar la VM de prueba y su volumen si decides dejar el piloto. La copia de /opt/atlas es independiente del repositorio. Revisa actualizaciones manualmente.

## 5. Comprobar y realizar una única llamada

En Ubuntu ejecuta

```sh
sudo asterisk -rx 'pjsip show registrations'
sudo asterisk -rx 'module show like audiosocket'
sudo asterisk -rx 'module show like res_srtp'
cd /opt/atlas
sudo -u asterisk ./venv/bin/python -m atlas.sip check
```

Espera **Registered**, módulos activos y la confirmación de Worker y síntesis. Si falla el registro, revisa las credenciales SIP del emisor, el dominio y TLS. El perfil presupone autenticación SIP con contraseña por TLS en sip.linphone.org:5061 y audio SRTP con SDES. Deben ser compatibles tanto con el servicio como con el receptor. No desactives la verificación de certificados ni el cifrado para forzar la conexión. Si el proveedor no admite este perfil, el piloto queda pendiente de ajustar. La prueba check consulta el Worker y sintetiza audio sin marcar.

Con el iPhone bloqueado y contigo, ejecuta

```sh
sudo -u asterisk ./venv/bin/python -m atlas.sip test
```

Comprueba el usuario de destino y escribe **LLAMAR**. Espera hasta 32 segundos. Contesta en el iPhone. Di «la promoción» mientras habla, prueba «para» y luego «cuelga». Si hay tono sin audio, comprueba el rango UDP, la IP pública, la negociación SRTP y el cortafuegos. Si se corta con ruido, prueba con auriculares. El detector interrumpe por volumen antes de la transcripción. Hay pausas por inferencia. Cuelga desde iOS si no reconoce la frase. Prueba el manos libres con el vehículo estacionado. No se garantiza que todos los coches permitan contestar una llamada VoIP desde el volante.

## 6. Solo tras una llamada correcta

En la VM activa los avisos por llamada con

```sh
sudo systemctl enable --now atlas-sip.timer
systemctl list-timers atlas-sip.timer
```

Ya puedes cerrar SSH y apagar el PC. La VM consulta cada 15 minutos de 10 a 20, hora canaria. La ruta manual permite por defecto un aviso de relevancia al día más el informe diario de las 16:00 de Canarias. Entre las 15 y las 17 se reserva la línea para el informe. Desactivar el temporizador pausa ambos. No hay rellamadas automáticas tras reservar el intento. Los fallos de preparación previos a marcar sí pueden reintentarse. ATLAS no limita la duración de una llamada activa. Tras tres minutos de silencio pregunta si sigues ahí y espera un minuto más antes de colgar. El número de destino no depende del modelo ni del registro turístico. Para detener las llamadas y revisar el estado usa

```sh
sudo systemctl disable --now atlas-sip.timer
sudo systemctl stop atlas-sip.service
sudo journalctl -u atlas-sip.service -n 25
```

No compartas registros que contengan direcciones SIP o datos privados. El modo alternativo con Safari sigue disponible aunque la VM esté apagada. [AudioSocket](https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/) · [Marcación por archivos](https://docs.asterisk.org/Configuration/Interfaces/Asterisk-Call-Files/) · [Parámetros PJSIP](https://docs.asterisk.org/Latest_API/API_Documentation/Module_Configuration/res_pjsip/).
