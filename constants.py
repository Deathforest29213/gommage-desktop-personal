from enum import Enum


class Category(str, Enum):
    REAGENT = "reagent"
    CALIBRATOR = "calibrator"
    ALCOHOL = "alcohol"
    EXTRA = "extra"


class Status(str, Enum):
    IN_USE = "in_use"
    EXPIRED = "expired"


class OrderBy(str, Enum):
    id = "id"
    _id = "-id"
    barcode = "barcode"
    _barcode = "-barcode"
    name = "name"
    _name = "-name"
    batch = "batch"
    _batch = "-batch"
    quantity = "quantity"
    _quantity = "-quantity"
    category = "category"
    _category = "-category"
    manufacturer = "manufacturer"
    _manufacturer = "-manufacturer"
    expiration = "expiration"
    _expiration = "-expiration"
    created_at = "created_at"
    _created_at = "-created_at"
    updated_at = "updated_at"
    _updated_at = "-updated_at"


DAYS_OF_WEEK = (
    "Lunes",
    "Martes",
    "Miércoles",
    "Jueves",
    "Viernes",
    "Sábado",
    "Domingo",
)

COLORS = {
    "info": "#1e3a8a",
    "success": "#065f46",
    "warning": "#92400e",
    "error": "#7f1d1d",
}

CATEGORY_TRANS = {
    Category.ALCOHOL: "Alcohol",
    Category.CALIBRATOR: "Calibrador",
    Category.EXTRA: "Extra",
    Category.REAGENT: "Reactivo",
}

STATUS_TRANS = {Status.EXPIRED: "Expirado", Status.IN_USE: "En uso"}
