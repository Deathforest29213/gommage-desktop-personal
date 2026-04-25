from dataclasses import dataclass
from typing import Final

from config import settings
from data_platform import UrlBase


@dataclass(frozen=True)
class Hosts:
    gommage_api: UrlBase
    gommage_core: UrlBase


HOSTS: Final[Hosts] = Hosts(
    gommage_api=UrlBase(route=settings.GOMMAGE_API_URL),
    gommage_core=UrlBase(route=settings.GOMMAGE_CORE_URL),
)

__all__ = ["HOSTS", "Hosts"]
