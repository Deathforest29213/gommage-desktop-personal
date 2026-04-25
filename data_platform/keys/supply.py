from pyside_query.query_client.keys import Key, k


class SupplyKey:
    @staticmethod
    def all() -> Key:
        return k("Supplykey")

    @classmethod
    def by_status(cls, status: str) -> Key:
        return cls.all().extend({"status": status})

    @classmethod
    def by_order_by(cls, order_by: str) -> Key:
        return cls.all().extend({"order_by": order_by})

    @classmethod
    def by_status_and_order_by(cls, status: str, order_by: str) -> Key:
        return cls.by_status(status).extend({"order_by": order_by})

    @classmethod
    def by_status_and_order_by_and_page(cls, status: str, order_by: str, page: int) -> Key:
        return cls.by_status_and_order_by(status, order_by).extend({"page": page})

    @classmethod
    def by_id_or_barcode(cls, id_or_barcode: str) -> Key:
        return cls.all().extend({"id_or_barcode": id_or_barcode})

    @staticmethod
    def records() -> Key:
        return k("RecordKey")

    @classmethod
    def records_by_page(cls, page: int) -> Key:
        return cls.records().extend({"page": page})

    # New API keys ---------------------------------------------------------
    @staticmethod
    def families() -> Key:
        return k("SupplyFamilies")

    @staticmethod
    def locations() -> Key:
        return k("SupplyLocations")

    @staticmethod
    def inventory() -> Key:
        return k("SupplyInventory")

    @staticmethod
    def residues() -> Key:
        return k("SupplyResidues")

    @staticmethod
    def expiring() -> Key:
        return k("SupplyExpiring")

    @staticmethod
    def product(supply_id: int) -> Key:
        return k("SupplyProduct").extend({"id": supply_id})

    @staticmethod
    def product_list() -> Key:
        return k("SupplyProductList")

    @staticmethod
    def dispatch(dispatch_id: int) -> Key:
        return k("SupplyDispatch").extend({"id": dispatch_id})
