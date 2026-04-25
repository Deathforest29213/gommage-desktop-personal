# Release scripts

Estos scripts generan el ZIP del update y un JSON de payload para crear el release en la API.
El manifest firmado lo emite la API usando KMS.

## Flujo recomendado

1. Build del desktop (Nuitka):

```bash
python scripts/release/build_desktop.py
```

2. Build del updater (Go):

```bash
set UPDATES_PUBLIC_KEY_B64=...
python scripts/release/build_updater.py
```

3. Empaquetar ZIP plano:

```bash
python scripts/release/package_update.py --input-dir dist/Xiramed.dist
```

4. Generar payload del release (firma local del ZIP):

```bash
set UPDATES_SIGNING_KEY_B64=...
python scripts/release/run_release.py --channel stable --base-url https://cdn.ejemplo.com/updates/stable
```

Esto genera `dist/updates/release-payload-<channel>.json` con `sha256`, `sig_ed25519` y `size_bytes`
para que crees el release en la API. Usa `--artifact-type` si necesitas algo distinto de `desktop`.

## Publicar en la API

```bash
set PLATFORM_JWT=...
python scripts/release/publish_release.py dist/updates/release-payload-stable.json --api-base https://api.ejemplo.com
```

## Orquestacion completa

```bash
set UPDATES_SIGNING_KEY_B64=...
python scripts/release/run_release.py --channel stable --base-url https://cdn.ejemplo.com/updates/stable
```

## Variables de entorno

- `UPDATES_SIGNING_KEY_B64`: clave privada Ed25519 (base64) usada para firmar los ZIP.
- `UPDATES_PUBLIC_KEY_B64`: clave pública Ed25519 (base64) embebida en el updater.
- `UPDATES_MANIFEST_PUBLIC_KEY_B64`: clave pública Ed25519 (base64) usada al validar el manifest servido por la API.
- `R2_*`: variables opcionales para `upload_artifacts.py` (R2/S3 compatible).
- `R2_CACHE_CONTROL`: override de `Cache-Control` para `upload_artifacts.py`.
- `INSTALLER_SIGNING_KEY_B64`: clave privada Ed25519 (base64) usada para firmar installers.

## Releases de installer (API)

Genera el payload de release con `sha256`/`sig_ed25519` para instaladores cross-platform:

```bash
python scripts/release/build_installer_release.py \
  --channel stable \
  --base-url https://cdn.ejemplo.com/installers/stable \
  --asset win x64 dist/XiramedInstaller-1.2.3.exe \
  --asset mac arm64 dist/Xiramed-1.2.3.dmg \
  --output dist/updates/installer-release-payload-stable.json
```

Para subir a R2 con cache largo:

```bash
python scripts/release/upload_artifacts.py \
  --file dist/XiramedInstaller-1.2.3.exe \
  --file dist/Xiramed-1.2.3.dmg \
  --prefix installers/stable \
  --cache-control "public, max-age=31536000, immutable"
```

Publicar en la API:

```bash
python scripts/release/publish_release.py \
  dist/updates/installer-release-payload-stable.json \
  --api-base https://api.ejemplo.com \
  --kind installer
```
