# Data Access Architecture

La aplicación usa una capa de repositorios para abstraer si los datos provienen del backend HTTP (“online”) o de la base SQLite local (“offline”). El objetivo es que la GUI siempre consuma los mismos modelos (`data_platform/types/data_models.py`) sin importar la fuente.

## Componentes

| Capa | Ubicación | Descripción |
|------|-----------|-------------|
| Servicios online | `data_platform/services/online/*` | Adaptadores que realizan peticiones HTTP al backend (idénticos a los antiguos `api/services`). |
| Servicios offline | `data_platform/services/offline/*` | Consultas Peewee contra la base local (`db/__init__.py` y `db/generated_models.py`). |
| Mappers | `data_platform/data_access/mappers/*` | Transforman payloads (online/offline) en los dataclasses de `data_platform/types/data_models.py`. |
| Repositorios | `data_platform/data_access/repositories/base.py` | Define protocolos (p. ej. `SupplyRepository`). |
| Adaptadores | `data_platform/data_access/adapters/{remote,local}/*` | Implementan los protocolos usando los servicios correspondientes y los mappers. |
| Factory | `data_platform/data_access/factory.py` | Inspecciona `LicenseStore.is_local_license()` y regresa el adaptador apropiado (cacheado). |

Actualmente solo el dominio de insumos (“supplies”) está migrado a este flujo, pero el patrón se repetirá para inventario, despachos, etc.

## Regenerar modelos Peewee

Cuando necesites reflejar cambios en la base local (`insumos.db`), ejecuta:

```bash
python scripts/generate_models.py \
  --db-path "$(python -c 'from utils import get_datadir; import pathlib; print(pathlib.Path(get_datadir()) / \"insumos.db\")')" \
  --output db/generated_models.py
```

El script:
1. Usa `SqliteExtDatabase` para preservar campos JSON.
2. Genera modelos Peewee completos (no solo un esquema legible) para que los servicios offline puedan usarlos.
3. Sobrescribe `db/generated_models.py`; no lo edites a mano.

## Selección de fuente de datos

```python
from data_platform.data_access.factory import get_supply_repository

repo = get_supply_repository()
families = await repo.list_families()  # Siempre retorna dataclasses SupplyFamilyData
```

- **Licencia local (`LicenseStore.is_local_license() -> True`)** → `LocalSupplyAdapter`, con Peewee.
- **Licencia remota** → `RemoteSupplyAdapter`, con HTTP.
- Es sencillo introducir estrategias mixtas (por ejemplo, fallback offline si falla el backend) modificando la factory.

## Troubleshooting

| Problema | Sugerencia |
|----------|-----------|
| **Sincronización de artefactos falla** | Verifica que la licencia sea de tipo “local” y que `OPS_SIGNING_PUBLIC_KEY_PEM` esté configurado. |
| **Datos locales corruptos / inconsistentes** | Cierra la app y elimina `offline_state.json` y/o `insumos.db` en el directorio devuelto por `utils.get_datadir()`. Al reabrir, se regeneran. |
| **Modelos Peewee desactualizados** | Vuelve a correr `scripts/generate_models.py` (ver comando arriba). |
| **Repositorios siempre devuelven datos remotos** | Forza una licencia local o inspecciona `LicenseStore.is_local_license()` para confirmar que se está leyendo el estado correcto (`license_state.json`). |
| **Errores de mapeo** | Añade logs temporales en `data_platform/data_access/mappers/*` o en los adaptadores para verificar los payloads. |

## Próximos pasos

- Completar la migración para inventario y despachos siguiendo esta misma estructura.
- Añadir pruebas unitarias de mappers/adaptadores (cuando esté habilitado).
- Documentar flujos de fallbacks/caching si se introducen en la factory.
