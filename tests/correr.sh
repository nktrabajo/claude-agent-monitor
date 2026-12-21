#!/usr/bin/env bash
# Corre los cinco grupos de pruebas a la vez (son independientes: cada una usa su carpeta y sus procesos).
cd "$(dirname "$0")/.." || exit 1
fallo=0; pids=()
for g in Comandos Estados Lectura Pantalla Recursos; do python3 -B tests/prueba_monitor.py "$g" & pids+=($!); done
for p in "${pids[@]}"; do wait "$p" || fallo=1; done
exit $fallo
