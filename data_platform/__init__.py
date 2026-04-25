from dataclasses import dataclass, field
from typing import Generic, Mapping, Self, Sequence, TypeVar, cast


class InvalidPathParam(ValueError):
    def __init__(self, route: str, param: str) -> None:
        super().__init__(f"Path param '{param}' is not present in route '{route}'")
        self.route = route
        self.param = param


def validate_path_params_in_route(route: str, path_params: Sequence[str]) -> None:
    for param in path_params:
        placeholder = "{" + param + "}"
        if placeholder not in route:
            raise InvalidPathParam(route, param)


K = TypeVar("K", bound=str)


def url_format(
    string: str,
    args: Mapping[K, str | None] | None = None,
) -> str:
    if args is None:
        return string

    new_string = string
    first_query = True

    for key, value in args.items():
        if value is None:
            continue

        placeholder = "{" + str(key) + "}"
        if placeholder in new_string:
            new_string = new_string.replace(placeholder, value, 1)
        else:
            new_string += ("?" if first_query else "&") + f"{key}={value}"
            first_query = False

    return new_string


P = TypeVar("P", bound=str)
Q = TypeVar("Q", bound=str)
Opt = TypeVar("Opt", bound=str)
P2 = TypeVar("P2", bound=str)
Q2 = TypeVar("Q2", bound=str)
O2 = TypeVar("O2", bound=str)


@dataclass(slots=True)
class Url(Generic[P, Q, Opt]):
    route: str
    path_params: tuple[P, ...] = field(default_factory=tuple)
    required_query_params: tuple[Q, ...] = field(default_factory=tuple)
    optional_query_params: tuple[Opt, ...] = field(default_factory=tuple)
    default_values: dict[Opt, str | None] = field(default_factory=dict)

    def __post_init__(self) -> None:
        validate_path_params_in_route(self.route, self.path_params)

    def get_url(
        self,
        args: Mapping[P | Q | Opt, str | None] | None = None,
    ) -> str:
        merged: dict[str, str | None] = {}

        for okey, oval in self.default_values.items():
            merged[okey] = oval

        if args is not None:
            for akey, aval in args.items():
                merged[str(akey)] = aval

        return url_format(self.route, merged)

    def set_default_values(self, default_values: Mapping[Opt, str | None]) -> Self:
        if default_values:
            new_defaults: dict[Opt, str | None] = dict(self.default_values)
            for k, v in default_values.items():
                new_defaults[k] = v
            self.default_values = new_defaults
        return self

    def in_(
        self,
        *,
        route: str,
        path_params: Sequence[P2] | None = None,
        required_query_params: Sequence[Q2] | None = None,
        optional_query_params: Sequence[O2] | None = None,
    ) -> "Url[P | P2, Q | Q2, Opt | O2]":
        new_route = self.route + route

        if path_params:
            new_path = cast(tuple[P | P2, ...], self.path_params + tuple(path_params))
        else:
            new_path = cast(tuple[P | P2, ...], self.path_params)

        if required_query_params:
            new_req = cast(
                tuple[Q | Q2, ...],
                self.required_query_params + tuple(required_query_params),
            )
        else:
            new_req = cast(tuple[Q | Q2, ...], self.required_query_params)

        if optional_query_params:
            new_opt = cast(
                tuple[Opt | O2, ...],
                self.optional_query_params + tuple(optional_query_params),
            )
        else:
            new_opt = cast(tuple[Opt | O2, ...], self.optional_query_params)

        result = Url(
            route=new_route,
            path_params=new_path,
            required_query_params=new_req,
            optional_query_params=new_opt,
            default_values=cast(dict[Opt | O2, str | None], self.default_values),
        )
        return result


UrlBase = Url[str, str, str]
__all__ = ["Url", "UrlBase"]
