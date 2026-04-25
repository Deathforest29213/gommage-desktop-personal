from pyside_query.query_client.keys import Key, k


class LicenseKey:
    @staticmethod
    def manifest() -> Key:
        return k("License", "Manifest")

    @staticmethod
    def ready() -> Key:
        return k("License", "Ready")


__all__ = ["LicenseKey"]
