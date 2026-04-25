from pyside_query.query_client.keys import Key, k


class InventoryAnalyticsKey:
    @staticmethod
    def summary(
        *,
        expiring_weeks: int,
        location_id: int | None,
        family_id: str | None,
    ) -> Key:
        return k("InventoryAnalyticsSummary").extend(
            {
                "expiring_weeks": expiring_weeks,
                "location_id": location_id,
                "family_id": family_id,
            }
        )

    @staticmethod
    def startup_kpis(
        *,
        expiring_weeks: int,
        location_id: int | None,
        family_id: str | None,
    ) -> Key:
        return k("InventoryAnalyticsStartupKpis").extend(
            {
                "expiring_weeks": expiring_weeks,
                "location_id": location_id,
                "family_id": family_id,
            }
        )

    @staticmethod
    def stockout_risk(
        *,
        days: int,
        location_id: int | None,
        family_id: str | None,
    ) -> Key:
        return k("InventoryAnalyticsStockoutRisk").extend(
            {
                "days": days,
                "location_id": location_id,
                "family_id": family_id,
            }
        )


__all__ = ["InventoryAnalyticsKey"]
