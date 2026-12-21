<p align="center">
  <img src="resources/monitor.svg" alt="Ícono de Claude Agent Monitor" width="110">
</p>

<h1 align="center">Claude Agent Monitor</h1>

<p align="center">
  Una ventana de escritorio para Linux que muestra qué está haciendo <b>de verdad</b> cada agente de Claude Code, y cuál se quedó pegado.<br>
  <a href="#instalar">Instalar</a> · <a href="#qué-significa-cada-estado">Estados</a> · <a href="#cómo-funciona">Cómo funciona</a> · <a href="#limitaciones">Limitaciones</a> · <a href="README.md">English</a>
</p>

<p align="center">
  <img src="assets/horizontal.png" alt="Lista de agentes con uno pegado y su comando abierto a la derecha" width="860">
</p>

Nació cuando un agente dijo que una suite de pruebas estaba corriendo en segundo plano, y no era
así. A mitad del comando, un `cat > archivo` sin entrada se quedó esperando para siempre y la suite
nunca arrancó. Claude Code seguía mostrando el comando como en ejecución.

Este monitor no depende de lo que diga el agente. Mira los procesos: si usan CPU, si leen o
escriben, y qué están esperando.

> Proyecto independiente, sin relación con Anthropic ni respaldo suyo. «Claude» y «Claude Code»
> son marcas de Anthropic.

## Qué hace

- Todos los agentes en una pantalla: nombre, ID de sesión, PID, proyecto, tarea y última actividad.
- Los pegados salen primero, con el motivo: *«cat» espera una entrada que no llega*.
- Con un clic en un agente se ven sus comandos abiertos con la salida en vivo, lo último que dijo y
  lo más reciente que ejecutó, con sus resultados.
- Los subagentes salen debajo del agente que los lanzó.
- Se acomoda a pantallas verticales: el detalle pasa abajo de la lista.
- Si el monitor mismo no logra leer los datos, lo dice en vez de mostrar una foto vieja.
- Solo lee. No usa la red, no gasta tokens y no hay que configurar nada en Claude Code.

## Requisitos

- Linux con Python 3.10 o posterior.
- [Claude Code](https://code.claude.com) corriendo con el mismo usuario.
- PySide6 y psutil.

Desarrollado en Debian 13 (GNOME, X11) con Claude Code 2.1.354. En otras distribuciones debería
funcionar, pero no se ha probado.

## Instalar

En Debian 13:

```bash
sudo apt install git rsync python3-pyside6.qtwidgets python3-psutil
git clone https://github.com/nktrabajo/claude-agent-monitor.git
cd claude-agent-monitor
./instalar.sh
```

Queda en el menú de aplicaciones como **Claude Agent Monitor**. El instalador copia el programa a
`~/.local/share/claude-agent-monitor` y no necesita permisos de administrador.

Para usarlo sin instalar: `python3 monitor.py`. Si su distribución no trae los paquetes, en este
modo sirve `pip install PySide6 psutil` dentro de un entorno virtual.

**Actualizar:** `git pull && ./instalar.sh`, y volver a abrir la ventana.
**Desinstalar:** `./instalar.sh --quitar`.

## Uso

| Acción | Cómo |
|---|---|
| Ver el detalle de un agente | Clic en su tarjeta |
| Ver un comando completo y su resultado | Clic en él, en el detalle |
| Cambiar el tamaño de la letra | `Ctrl` `+` / `Ctrl` `-` |
| Ocultar los agentes que ya no existen | Quitar la marca de *Ver caídos* |
| Ver lo mismo en la terminal | `python3 monitor.py --texto 50` |

`--texto 50` observa durante 50 segundos antes de contestar. Un comando pegado no se puede señalar
hasta haberlo observado unos 45 segundos, y lo mismo pasa al abrir la ventana.

### Los gráficos de arriba

CPU, RAM, swap, red y disco del equipo en los últimos dos minutos, una lectura por segundo. Al pasar el
ratón se ve el valor de ese momento.

- Un gráfico se pone **amarillo** o **rojo** según la tabla. El rojo también manda un aviso de escritorio
  (con `notify-send`, del paquete `libnotify-bin`) y sale en el título de la ventana.

  | | Amarillo | Rojo |
  |---|---|---|
  | RAM | 80 % | 90 % por 5 segundos |
  | Swap | 50 % | 80 % por 5 segundos |
  | CPU | 90 % por 1 minuto | 90 % por 5 minutos |

  Es un aviso por episodio, con al menos 5 minutos entre dos del mismo recurso, y solo con la ventana
  abierta. Los límites están en [`src/equipo/alertas.py`](src/equipo/alertas.py).
- En red, ↓ es lo que baja y ↑ lo que sube; en disco, L es lectura y E es escritura. El eje se ajusta solo
  y dice su tope.
- Red y disco suman solo los aparatos físicos: lo que pasa por una VPN no se cuenta dos veces.
- Si el equipo se congela y no hay lecturas, la línea se corta.

### Qué significa cada estado

| Estado | Cuándo |
|---|---|
| 🔴 Posible pegado | Un comando lleva 5 minutos sin CPU, lecturas, escrituras, salida ni procesos nuevos; o un agente ocupado lleva 10 minutos callado |
| 🟡 Te espera | Hizo una pregunta o necesita un permiso |
| 🟢 Trabajando | Hay actividad reciente |
| ⚪ Libre | Terminó y no tiene nada abierto |
| ⚫ Caído | Su proceso ya no existe |

Un agente con un comando pegado sale en rojo aunque otro de sus comandos sí avance.

Hay dos casos que no se señalan a propósito: un comando que solo corre un servidor, y uno que
espera un candado de archivo que tiene otro.

Los límites son las constantes del inicio de [`src/agentes/recolector.py`](src/agentes/recolector.py):
`COMANDO_QUIETO` y `AGENTE_CALLADO`, en segundos.

## Privacidad

La ventana muestra los comandos de sus agentes y lo que escriben, **que puede incluir contraseñas o
claves**. Téngalo en cuenta al compartir pantalla.

Todo se queda en su equipo. El monitor solo escribe la configuración de la ventana, en
`~/.config/ITCorp/ClaudeAgentMonitor.conf`, y un log en `~/Logs/` si falla una lectura.

## Cómo funciona

Cada 2,5 segundos junta:

| De dónde | Qué aporta |
|---|---|
| `~/.claude/sessions/*.json` | Sesiones: PID, nombre y estado declarado |
| `~/.claude/projects/*/<sesión>.jsonl` | Comandos, resultados y mensajes |
| `<sesión>/subagents/` | Subagentes |
| `~/.claude/jobs/*/state.json` | Si un agente de fondo está bloqueado |
| `/proc` y `/sys` | Recursos del equipo, cada segundo |
| `/proc` | Comandos abiertos, CPU, lecturas y escrituras, y qué espera cada proceso |

El nombre de la tarea es opcional. Si existe `~/.local/share/trabajos/*.json`, el monitor muestra
también la tarea anotada ahí para cada sesión:

```json
{"en_curso": [{"id": 1, "que": "Descripción", "sesion": "<id de sesión>", "pid": 1234, "desde": 1797882610}]}
```

## Limitaciones

- **«Posible» es literal.** Una espera de red larga, como un SSH lento, se ve igual que un comando pegado.
- Un bucle que revisa algo que nunca se cumple parece activo.
- Los subagentes no tienen proceso propio: de ellos solo se puede medir cuánto llevan callados.
- Lee archivos internos de Claude Code, que no son una interfaz pública. **Una actualización puede romperlo.**
- Solo ve los agentes de este equipo y de su usuario, no las sesiones en la nube.

## Desarrollo

```bash
bash tests/correr.sh       # pruebas, unos 10 segundos
python3 tools/demo.py      # la ventana con agentes inventados
```

Las pruebas usan procesos reales y una carpeta de Claude Code temporal; nunca leen la suya. Los
reportes y los pull requests son bienvenidos en español o en inglés. Si adjunta una captura, sáquela
de la demo o revise que no muestre nada privado.

## Licencia

[MIT](LICENSE) © 2026 Neils Karlson. PySide6 y psutil son paquetes aparte, con sus propias licencias.
