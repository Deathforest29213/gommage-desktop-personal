import secrets

import keyring

SERVICE = "gommage-desktop-test"
KEY_SMALL = "test-small"
KEY_LARGE = "test-large"


def test_keyring() -> None:
    print("--- Diagnosticando Keyring (Almacenamiento Seguro) ---")

    # Pruebe 1: Escritura pequeña (comprobar si el sistema funciona)
    try:
        print(f"1. Intentando guardar dato pequeño en servicio '{SERVICE}'...")
        keyring.set_password(SERVICE, KEY_SMALL, "test-data-123")
        saved = keyring.get_password(SERVICE, KEY_SMALL)
        if saved == "test-data-123":
            print("   [OK] Escritura y lectura pequeña exitosa.")
        else:
            print(f"   [FALLO] Se leyó algo distinto: {saved}")
    except Exception as e:
        print(f"   [ERROR CRITICO] Falló escritura pequeña: {e}")
        return

    # Parte 2: Escritura grande (simular token JWT largo)
    # Un JWT puede tener facilmente 1000-2000 caracteres.
    # El limite de Windows CredMan es ~2560 bytes para algunas versiones, o 5120.

    try:
        print("\n2. Intentando guardar dato GRANDE (2500 chars)...")
        large_data = secrets.token_hex(1250)  # 2500 chars
        keyring.set_password(SERVICE, KEY_LARGE, large_data)
        saved_large = keyring.get_password(SERVICE, KEY_LARGE)
        if saved_large == large_data:
            print("   [OK] Escritura y lectura GRANDE exitosa (2500 chars).")
        else:
            print("   [FALLO] La data grande no coincide.")
    except Exception as e:
        print(f"   [ERROR] Falló escritura grande: {e}")

    # Limpieza
    try:
        keyring.delete_password(SERVICE, KEY_SMALL)
        keyring.delete_password(SERVICE, KEY_LARGE)
        print("\n[INFO] Limpieza de credenciales de prueba realizada.")
    except Exception:
        pass


if __name__ == "__main__":
    test_keyring()
