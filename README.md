# Gommage Desktop (Xiramed APP)

Applicación de escritorio con **Pyside6**, **Peewee**, **Marshmallow** y **SQLite** (local).

---

## Stack
- Pyside6 (UI)
- Peewee (ORM)
- Marshmallow (schemas)
- SQLite

---

## Requisitos
- Python 3.12+

---

## Configuración

### 1) Dependencias
```bash
pip install -r requirements.txt
```

### 2) Dev setup

```bash
pip install --upgrade pip pipx
pip install pre-commit
sh scripts/dev-setup.sh
```

### Variables `.env`

```
GOMMAGE_API_URL=https://api.ejemplo.com
GOMMAGE_CORE_URL=https://core.ejemplo.com
UPDATES_CHANNEL=stable
UPDATES_PUBLIC_KEY_B64=...
UPDATES_MANIFEST_PUBLIC_KEY_B64=...
# opcional: UPDATES_ROLLOUT_SECRET=mi-secreto-de-rollout
# opcional: ruta absoluta al binario del updater
UPDATES_UPDATER_PATH=/ruta/a/Updater
```

### 3) Bootstrap seguro (Keyring)

Para distribuciones empaquetadas sin `.env`, inicializa la configuración en el keyring del sistema:

```bash
python bootstrap.py --url https://api.ejemplo.com/v1/bootstrap
```

También puedes definir `GOMMAGE_BOOTSTRAP_URL` y omitir `--url`. El script lee el payload firmado del backend, guarda `GOMMAGE_API_URL`, `GOMMAGE_CORE_URL`, `UPDATES_CHANNEL`, `UPDATES_PUBLIC_KEY_B64`, `UPDATES_MANIFEST_PUBLIC_KEY_B64`, etc. en el servicio `GommageDesktop` del keyring, y la app los cargará automáticamente en el siguiente arranque.
La firma JWS se valida con la clave pública `bootstrap-offline` embebida; si no coincide, no se escribirá ninguna configuración.
---

## Nota sobre auth (Core)

El flujo de autenticación se sirve desde el servicio Core. La app desktop asume que `GET /v1/auth/users/me`
devuelve el mismo payload histórico (incluyendo `full_name`, `email`, `business_name`, `business_id`, etc.)
para mantener compatibilidad con la UI de Perfil.

## Refresh automático de bootstrap

La app reintenta bootstrap al iniciar si la última ejecución fue hace más de 24h (configurable con
`GOMMAGE_BOOTSTRAP_REFRESH_HOURS`). Para forzar en cada inicio usa `GOMMAGE_BOOTSTRAP_REFRESH=1`.

## Ejecución local
```bash
python main.py
```

---

## Logs

- Ruta: `get_datadir()/logs/app.log` (en Windows `%LOCALAPPDATA%\\Xiramed Desktop\\logs\\app.log`).
- Rotación: 5 MB x 3 archivos (`app.log`, `app.log.1`, `app.log.2`, `app.log.3`).
- Fallos nativos: `crash.log` en la misma carpeta registra fallos severos (`faulthandler`).

## Sistema de auto-actualización

- **Estado local**: `update_state.json` se guarda en `get_datadir()` (por ejemplo `~/.local/share/gommage-desktop/update_state.json` o `%LOCALAPPDATA%\\Xiramed Desktop\\update_state.json`). Allí se registran `etag`, versión actual, y se marca el ciclo (`status` = `ready`, `installing`, `failed`, `applied`).
- **Descarga del paquete**: los archivos `.zip` se descargan a `get_datadir()/updates/`. Cada paquete se valida por SHA256 y firma Ed25519 (`UPDATES_PUBLIC_KEY_B64`).
- **Manifest firmado**: la API entrega `payload` + `signature` (JWS) firmado con KMS; la app lo verifica con `UPDATES_MANIFEST_PUBLIC_KEY_B64`.
- **Lanzador externo**: `UPDATES_UPDATER_PATH` permite forzar la ruta al binario Go. Si no se define, se busca `Updater`/`Updater.exe` junto al ejecutable o dentro del directorio de datos.
- **Canal de distribución**: configurable vía `UPDATES_CHANNEL` en `.env`. Se usa para todos los GET/POST al backend.
- **Telemetría**: `updates/report.py` envía `POST /updates/report` con `result` (`download_success`, `download_error`, `apply_error`, `apply_success`). Se invoca al descargar, al fallar y al detectar estado aplicado tras reinicio. Si la red falla, se loguea un warning y se volverá a intentar en el siguiente evento.
- **Logs**: la descarga y el updater escriben en `~/.local/share/gommage-desktop/updates/updater.log` o `%LOCALAPPDATA%\\Xiramed Desktop\\updates\\updater.log`. Para depurar, revisa esa ruta y el `status` en `update_state.json`.
- **Distribución**: cuando el updater Go esté listo, agrega `UPDATES_UPDATER_PATH` al pipeline Nuitka para incluirlo dentro del bundle o empaquetarlo en `assets/`. Asegúrate de exportar también la clave pública (`UPDATES_PUBLIC_KEY_B64`) en el entorno de build para embedirla en el updater.

### Empaquetado de updates

Los scripts en `scripts/release/` generan el ZIP plano y un payload para crear el release en la API.
El manifest firmado lo emite la API con KMS. El ZIP no debe contener una carpeta raíz: el updater espera encontrar los archivos en la raíz.

Ejemplo rápido (Windows, un solo artefacto):

```bash
set UPDATES_SIGNING_KEY_B64=...  # clave privada Ed25519 para ZIP (base64)
python scripts/release/run_release.py --channel stable --base-url https://cdn.ejemplo.com/updates/stable
```

Formato del payload de release (para enviar a la API):

```json
{
  "version": "0.0.1",
  "channel": "stable",
  "assets": [
    {
      "os": "win",
      "arch": "x64",
      "artifact_type": "desktop",
      "url": "https://cdn.ejemplo.com/updates/stable/app-0.0.1-win-x64.zip",
      "sha256": "...",
      "sig_ed25519": "...",
      "size_bytes": 123456
    }
  ]
}
```
La API convierte este payload en un `manifest.json` firmado (JWS) cuando sirve `/updates/{channel}/manifest.json`.

---

## Plan offline y sincronización de migraciones

- **Auto-actualización (beta):** Al iniciar, la aplicación consulta `/updates/{canal}/manifest.json` en la API (canal configurable via `UPDATES_CHANNEL` en `.env`). El resultado se cachea en `update_state.json` dentro del directorio de datos, reutilizado para conservar el `ETag` y evitar descargas innecesarias.
- **Descarga y firma:** El módulo `updates.download` guarda el paquete en `~/.local/share/gommage-desktop/updates/` (o `%LOCALAPPDATA%\\Xiramed Desktop\\updates\\` en Windows), valida `sha256` y verifica la firma Ed25519 usando la clave pública `UPDATES_PUBLIC_KEY_B64` definida en `.env`.
- **Manifest firmado:** `updates.service` valida el JWS del manifest con `UPDATES_MANIFEST_PUBLIC_KEY_B64` antes de procesar versiones.
- **Lanzador externo:** `updates.launcher` resuelve la ruta del binario (usa `UPDATES_UPDATER_PATH` o busca `Updater` en el directorio de datos) y lo ejecuta con los parámetros necesarios (`--package`, `--channel`, `--target-version`, `--pid`). El estado queda marcado en `update_state.json` como `status="ready"` hasta que se invoque el updater.
- **Lugar para actualizaciones:** El módulo `updates/service.py` encapsula el chequeo inicial; allí conectaremos el descargador y el invocador del updater externo en los siguientes pasos.

- **Licencias locales:** La sincronización automática de artefactos offline solo se activa cuando la licencia instalada es de plan `local`. Tras activar y refrescar el token, la aplicación descarga el manifiesto y las migraciones nuevas antes de habilitar la navegación.
- **Modal de progreso:** Durante la sincronización se muestra un modal con el estado actual. Si la verificación falla (firma JWS inválida, checksum distinto, error HTTP, etc.) verás un mensaje y el botón “Reintentar sincronización offline” en la pestaña Perfil.
- **Reintentos manuales:** Desde Perfil → sección Licencia puedes lanzar la sincronización nuevamente en cualquier momento.
- **Almacenamiento local:** El estado se guarda en `offline_state.json` dentro del directorio de datos (`utils.get_datadir()`):
  - Linux: `~/.local/share/gommage-desktop/offline_state.json`
  - macOS: `~/Library/Application Support/gommage-desktop/offline_state.json`
  - Windows: `%LOCALAPPDATA%\\Xiramed Desktop\\offline_state.json`
  Para reiniciar la sincronización, cierra la app y elimina ese archivo antes de reabrirla.
- **Modelos Peewee opcionales:** Si necesitas regenerar modelos Peewee a partir de la base local, ejecuta `python scripts/generate_models.py --db-path "<ruta a insumos.db>" --output db/generated_models.py`. El script usa `SqliteExtDatabase` y coloca los modelos autogenerados en `db/generated_models.py` listos para los servicios offline.

---

## Data access dual (online/offline)

- Toda la obtención de datos pasa por `data_platform.data_access.factory.get_supply_repository()`, que inspecciona `LicenseStore.is_local_license()` y retorna el adaptador correcto:
  - `RemoteSupplyAdapter` → usa `data_platform.services.online.*` y mapea las respuestas HTTP a los dataclasses compartidos.
  - `LocalSupplyAdapter` → usa `data_platform.services.offline.*` (Peewee) sobre la base local y produce las mismas dataclasses.
- Los mappers en `data_platform/data_access/mappers` normalizan payloads de ambos mundos hacia los modelos descritos en `data_platform/types/data_models.py`, de modo que la GUI nunca depende de la fuente original.
- Para revisar el flujo completo (y próximos pasos de migración) consulta `docs/data_access.md`.

---

## Dependencias criptográficas y claves OPS

- `cryptography` es necesaria para verificar firmas JWS (EdDSA/RS256) en los artefactos offline. Asegúrate de tener instaladas las dependencias de compilación propias de tu plataforma.
- **Clave pública OPS:** Completa `OPS_SIGNING_PUBLIC_KEY_PEM` en `offline/verification.py` con la clave pública del propósito `bootstrap-offline`. El repositorio incluye un placeholder que provoca un error controlado si no se reemplaza.
  ```bash
  gcloud kms keys versions get-public-key 1 \
    --key=bootstrap-offline \
    --keyring=xiramed-keys \
    --location=southamerica-west1 \
    --format='get(pem)'
  ```
- **Rotación de claves:** Cuando operaciones rote la clave, sustituye el PEM y el `OPS_SIGNING_KID` por los nuevos valores y despliega la versión actualizada del escritorio. No se requieren cambios adicionales mientras el backend exponga el nuevo `kid`.

---

## Troubleshooting rápido

1. **Sincronización falla al inicio** → Verifica que la licencia sea plan `local` y que el PEM esté configurado correctamente.
2. **Checksum o firma inválida** → Regenera artefactos en el backend (`scripts/generate_offline_artifacts.py`) y publica el `.json` junto con su `.jws`.
3. **Base SQLite incoherente** → Cierra la app y borra `offline_state.json` (y `insumos.db` si corresponde); al abrir, se descargará todo desde cero.
4. **Errores de red persistentes** → Revisa conectividad y usa el botón “Reintentar sincronización offline”.
