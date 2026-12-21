#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# instalar.sh — instala o actualiza Claude Agent Monitor para ESTE usuario.
#
# Copia el programa a ~/.local/share (así no depende de dónde quedó el repositorio)
# y pone el acceso en el menú de aplicaciones. Se puede correr las veces que haga falta.
# No usa sudo ni toca la configuración de Claude Code.
#
#   ./instalar.sh            instalar o actualizar
#   ./instalar.sh --quitar   quitarlo
# ---------------------------------------------------------------------------
set -euo pipefail
ORIGEN="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESTINO="$HOME/.local/share/claude-agent-monitor"
ACCESO="$HOME/.local/share/applications/claude-agent-monitor.desktop"

if [ "${1:-}" = "--quitar" ]; then
  rm -rf "$DESTINO"; rm -f "$ACCESO"
  echo "Quitado."; exit 0
fi

python3 -c 'import PySide6.QtWidgets, psutil' 2>/dev/null || {
  echo "Falta una dependencia. Instalar con:"
  echo "  sudo apt install python3-pyside6.qtwidgets python3-psutil"; exit 1; }

mkdir -p "$DESTINO" "$(dirname "$ACCESO")"
rsync -a --delete --exclude='__pycache__/' "$ORIGEN/src" "$ORIGEN/resources" "$ORIGEN/monitor.py" "$DESTINO/"
cat > "$ACCESO" <<FIN
[Desktop Entry]
Type=Application
Name=Claude Agent Monitor
Comment=Qué está haciendo cada agente de Claude Code y cuál se quedó pegado
Exec=python3 $DESTINO/monitor.py
Icon=$DESTINO/resources/monitor.svg
Terminal=false
Categories=Development;
Keywords=claude;agentes;monitor;pegado;
StartupWMClass=claude-agent-monitor
FIN
update-desktop-database "$(dirname "$ACCESO")" 2>/dev/null || true
echo "Listo. Está en el menú como «Claude Agent Monitor»."
