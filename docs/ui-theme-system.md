# Sistema de diseño (v0.6)

Este documento resume los elementos base introducidos para soportar el rediseño de la interfaz de escritorio con modos claro y oscuro.

## Tokens principales

- **Temas disponibles:** `light`, `dark`.
- **Colores:** `background`, `surface`, `surface_alt`, `accent`, `text_*`, `success`, `warning`, `danger`, `divider`, `backdrop`, etc. Declarados en `gui/theme.py` (`DARK_THEME`, `LIGHT_THEME`).
- **Tipografía:** familia `"Inter, 'Segoe UI', Roboto"`, tamaños `base` (12 px) y `heading` (16 px), pesos `regular`, `medium`, `semibold`.
- **Espaciado:** múltiplos `xxs=2`, `xs=4`, `sm=8`, `md=12`, `lg=16`, `xl=24` píxeles.
- **Radios:** `xs=4`, `sm=6`, `md=10`, `lg=14`, `xl=18` píxeles.

La función `build_stylesheet()` genera el QSS global con estos valores. `ThemeManager` aplica el tema seleccionado y sincroniza el `QPalette` de Qt.

```python
from gui.theme import ThemeManager

manager = ThemeManager(root_widget)
manager.apply("dark")   # ó "light"
```

## Componentes base

- `SectionCard`: contenedor con título, acciones y cuerpo vertical. Asigna la propiedad `role="surface"` para usar los colores del tema.

  ```python
  from gui.components.molecule.section_card import SectionCard

  card = SectionCard("Insumos", "Gestión de productos")
  card.set_actions([refresh_button, export_button])
  card.add_body_widget(table_widget)
  ```

- `Badge`: etiqueta compacta con variantes `muted`, `success`, `warning`, `danger`. Utiliza la propiedad dinámica `type`.

  ```python
  from gui.components.particle import Badge, BadgeType

  status = Badge("Activa", BadgeType.SUCCESS)
  ```

- `Toolbar`: barra horizontal con secciones izquierda/centro/derecha y gestión opcional de tabs estilo pill.

  ```python
  from gui.components.system import Toolbar

  toolbar = Toolbar()
  toolbar.set_tabs(["Perfil", "Vencimientos", "Insumos", "Inventario"])
  toolbar.right.addWidget(theme_toggle_button)
  toolbar.tab_changed.connect(on_tab_changed)
  ```

Las tablas (`QTableView`), tooltips, botones y campos reciben el aspecto del tema automáticamente gracias al nuevo QSS base en `gui/theme.py`.
