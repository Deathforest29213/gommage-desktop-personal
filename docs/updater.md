# Sistema de Auto-Actualización

## Directorios y estado
- `update_state.json`: archivo JSON ubicado en el directorio de datos (`utils.get_datadir()`, en Windows `%LOCALAPPDATA%\\Xiramed Desktop`). Guarda la versión actual, `etag` y el estado del ciclo (`status = ready|installing|failed|applied`) junto con el paquete pendiente.
- Paquetes descargados: `get_datadir()/updates/` contiene los `.zip` listos para instalar. El updater Go debe consumirlos y moverlos a la carpeta de instalación.

## Formato de manifest

El endpoint `/updates/{channel}/manifest.json` debe responder un objeto firmado con JWS:

```json
{
  "payload": {
    "version": "0.0.1",
    "channel": "stable",
    "assets": [
      {
        "os": "win",
        "arch": "x64",
        "url": "https://cdn.ejemplo.com/updates/stable/app-0.0.1-win-x64.zip",
        "sha256": "...",
        "sig_ed25519": "...",
        "size_bytes": 123456
      }
    ],
    "rollout": 100,
    "notes_url": "https://ejemplo.com/notas/0.0.1"
  },
  "signature": "<compact-jws>"
}
```

`rollout` y `notes_url` son opcionales.

`signature` es un JWS compacto (header/payload/signature) firmado con la clave de updates (KMS).

## Variables de entorno relevantes
- `UPDATES_CHANNEL`: canal que se consulta en `/updates/{channel}/manifest.json`.
- `UPDATES_PUBLIC_KEY_B64`: clave pública (Ed25519) usada para verificar la firma del paquete.
- `UPDATES_MANIFEST_PUBLIC_KEY_B64`: clave pública (Ed25519) usada para verificar la firma del manifest.
- `UPDATES_ROLLOUT_SECRET`: opcional, permite que la app reproduzca la lógica de rollout determinístico.
- `UPDATES_UPDATER_PATH`: ruta al binario Go (`Updater`/`Updater.exe`). Si no se define, se buscan ubicaciones conocidas (junto al executable, directorio de datos, etc.).

## Telemetría
- `updates/report.py` envía `POST /updates/report` con `result` (`download_success`, `download_error`, `apply_error`, `apply_success`), versión, canal y `device_id`.
- La llamada es best-effort: si falla la red, se registra en `logging.warning` y se reintentará cuando ocurra un evento equivalente (nuevo intento de descarga, nueva detección de estado aplicado, etc.).

## Integración con el updater Go
- El binario debe aceptar los parámetros `--package`, `--channel`, `--target-version`, `--current-version`, `--pid`, `--expected-sha256`, `--expected-sig-ed25519` y escribir logs en `updates/updater.log`.
- El updater valida el ZIP usando una clave pública Ed25519 embebida en el binario (se inyecta en build con `-ldflags`).
- Al iniciar la instalación, la app marca `status = installing`. El updater debe, tras completar el swap, marcar `status = applied` (actualizando `update_state.json` o exponiendo un handshake que la app lea al reiniciar).
- Situaciones de rollback: si la app arranca y el estado seguía en `installing`, se interpreta como fallo y se marca `failed` mostrando un toast al usuario.

## Pipeline Nuitka y distribución
- Incluir `Updater`/`Updater.exe` en el bundle final (por ejemplo copiándolo a `get_datadir()` en el script post-build o empaquetándolo en `assets/`).
- Exportar las variables necesarias (`UPDATES_PUBLIC_KEY_B64`, `UPDATES_CHANNEL`, etc.) en el entorno de build.
- Validar que el archivo `update_state.json` se persiste fuera del sandbox para mantener el estado tras los reinicios.

## Scripts de release
- `scripts/release/run_release.py` builda el desktop y el updater, crea el ZIP plano y genera el payload para crear el release en la API.
- Variable requerida para firmar el ZIP: `UPDATES_SIGNING_KEY_B64` (clave privada Ed25519 en base64).
- El ZIP debe ser plano (sin carpeta raíz) para que el updater lo extraiga en `app-<version>.tmp`.
