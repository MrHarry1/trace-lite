"""Поиск схем: картин из нескольких операций, которые по отдельности выглядят обычно."""

from __future__ import annotations

from trace_lite.config import Config
from trace_lite.ledger import Ledger
from trace_lite.profiles import Profile
from trace_lite.schemes.base import Scheme
from trace_lite.schemes.bursts import find_bursts
from trace_lite.schemes.chains import find_chains
from trace_lite.schemes.fan_in import find_fan_in
from trace_lite.schemes.rings import find_rings
from trace_lite.schemes.structuring import find_structuring
from trace_lite.schemes.two_cities import find_two_cities


def find_schemes(ledger: Ledger, profiles: dict[str, Profile], config: Config) -> list[Scheme]:
    """Запускает все поиски. Цепочка, целиком лежащая внутри круга, отдельно не показывается."""
    rings = find_rings(ledger, config)
    chains = [
        chain for chain in find_chains(ledger, profiles, config)
        if not any(chain.transfer_ids <= ring.transfer_ids for ring in rings)
    ]
    found = [
        *chains,
        *rings,
        *find_fan_in(ledger, profiles, config),
        *find_structuring(ledger, profiles, config),
        *find_bursts(ledger, profiles, config),
        *find_two_cities(ledger, profiles, config),
    ]
    return sorted(found, key=lambda scheme: (scheme.started, scheme.id))
