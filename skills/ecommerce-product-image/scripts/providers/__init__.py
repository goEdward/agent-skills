"""Simulation only. Live generation is isolated in providers.live."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from PIL import Image, ImageDraw
from project import HOME, read, require

OPS = [
    "text_to_image",
    "image_to_image",
    "edit",
    "multi_reference",
    "inpaint",
    "outpaint",
    "mask_edit",
    "background_replace",
    "product_retouch",
    "local_repair",
]


@dataclass(frozen=True)
class Request:
    op: str
    prompt: str
    size: tuple[int, int]
    references: tuple[tuple[str, str], ...] = ()
    mask: str | None = None
    count: int = 1


class Provider(Protocol):
    def validate_provider(self) -> None: ...
    def get_capabilities(self) -> dict: ...
    def estimate_cost(self, request: Request) -> Decimal | None: ...
    def generate_image(
        self, request: Request, *, key: str, timeout: float
    ) -> list[Image.Image]: ...
    def edit_image(
        self, request: Request, *, key: str, timeout: float
    ) -> list[Image.Image]: ...


class Adapter:
    """Fail closed until vendor-specific encoding, transport, receipts and parsing exist."""

    def __init__(self, name, settings=None):
        self.name = name
        self.cfg = (settings or read(HOME / "config/providers.example.json"))[
            "providers"
        ][name]

    def validate_provider(self):
        require(self.cfg["enabled"] is True, "provider disabled")
        raise NotImplementedError("use generate for live requests")

    def get_capabilities(self):
        return self.cfg["capabilities"]

    def estimate_cost(self, request):
        return None

    def encode(self, request):
        raise NotImplementedError

    def parse(self, response):
        raise NotImplementedError

    def generate_image(self, request, *, key, timeout):
        self.validate_provider()

    edit_image = generate_image


class Mock:
    """Simulates the contract only. Makes no model call or product edits."""

    def __init__(self, name, fault=None):
        require(name in ("mock-a", "mock-b"), "unknown mock")
        self.name = name
        self.fault = fault

    def validate_provider(self):
        return None

    def get_capabilities(self):
        return {
            "ops": OPS if self.name == "mock-a" else OPS[:4],
            "max_refs": 6,
            "count": 4,
        }

    def estimate_cost(self, request):
        return Decimal("0.03" if self.name == "mock-a" else "0.02") * request.count

    def generate_image(self, request, *, key, timeout):
        if self.fault == "offline":
            self.fault = None
            raise ConnectionRefusedError("pre-send")
        if timeout <= 0 or self.fault == "timeout":
            raise TimeoutError
        results = []
        for i in range(request.count):
            im = Image.new(
                "RGB", request.size, "#233046" if self.name == "mock-a" else "#234B49"
            )
            ImageDraw.Draw(im).text(
                (20, 20), f"MOCK ONLY / {self.name} / {i + 1}", fill="white"
            )
            results.append(im)
        return results

    edit_image = generate_image


def select(request, strategy="auto", history=None):
    """Only mock metrics for one category, task and version may be passed here."""
    history = history or {}
    require(
        request.op in OPS and type(request.count) == int and 1 <= request.count <= 4,
        "unsupported operation or count",
    )
    require(request.op == "text_to_image" or request.references, "provide image roles")
    require(
        request.op != "multi_reference" or len({h for h, _ in request.references}) > 1,
        "more references required",
    )
    require(
        request.op not in ("inpaint", "mask_edit", "local_repair") or request.mask,
        "mask required",
    )
    if strategy in ("gemini", "gpt_image"):
        Adapter(strategy).validate_provider()
    choices = []
    for name in ("mock-a", "mock-b"):
        m = Mock(name)
        cap = m.get_capabilities()
        if (
            request.op in cap["ops"]
            and len(request.references) <= cap["max_refs"]
            and request.count <= cap["count"]
        ):
            choices.append(m)
    require(choices, "unsupported capability")
    if strategy == "ab":
        require(len(choices) == 2, "both providers must support this request")
        return choices
    if strategy in ("mock-a", "mock-b"):
        require(any(m.name == strategy for m in choices), "unsupported capability")
        return [Mock(strategy)]
    require(strategy in ("auto", "cost", "identity", "visual"), "unknown strategy")

    def rank(m):
        stats = history.get(m.name, {})
        price = m.estimate_cost(request)
        if strategy == "cost":
            return (price,)
        return (-stats.get(strategy, 0), stats.get("fail_rate", 0), price)

    return [min(choices, key=rank)]
