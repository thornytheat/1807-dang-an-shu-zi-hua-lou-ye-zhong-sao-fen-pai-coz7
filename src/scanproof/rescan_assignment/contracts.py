from dataclasses import dataclass, replace

@dataclass(frozen=True, slots=True)
class rescan_Candidate:
    reference: str
    area: str
    prediction: float
    band: tuple[float,float]
    request: int
    priority: float
    reasons: tuple[str,...]
    cutoff: float
    signals: tuple[dict,...]
    deadline: int
    source_revision: int

    def public(self):
        return {'reference': self.reference, 'area': self.area, 'prediction': self.prediction,
                'band': self.band, 'request': self.request, 'priority': self.priority, 'reasons': self.reasons,
                'cutoff': self.cutoff, 'signals': self.signals, 'deadline': self.deadline,
                'source_revision': self.source_revision}

@dataclass(frozen=True, slots=True)
class rescan_Placement:
    candidate: rescan_Candidate
    state: str
    units: int
    position: int | None
    resolution: tuple[str,...]
    locked: bool = False

    def public(self):
        return {**self.candidate.public(), 'state': self.state, 'units': self.units,
                'position': self.position, 'resolution': self.resolution, 'locked': self.locked}

@dataclass(frozen=True, slots=True)
class rescan_Plan:
    budget: int
    remaining: int
    queue: tuple[rescan_Placement,...]
    area_usage: tuple[tuple[str,int],...]

    def summary(self):
        rescan_totals = {}
        for rescan_item in self.queue:
            rescan_totals[rescan_item.state] = rescan_totals.get(rescan_item.state, 0) + 1
        return {'capacity': self.budget, 'used': self.budget-self.remaining, 'remaining': self.remaining,
                'states': rescan_totals, 'by_area': dict(self.area_usage), 'total': len(self.queue)}

@dataclass(frozen=True, slots=True)
class rescan_Trial:
    plan: rescan_Plan
    base_revision: int
    swap_limit: int
    swap_used: int
    active_swaps: tuple[str,...]
    area_exits: tuple[str,...]
    locked_references: tuple[str,...]

    def summary(self):
        return {**self.plan.summary(), 'swap_limit': self.swap_limit, 'swap_used': self.swap_used,
                'active_swaps': len(self.active_swaps), 'area_exits': len(self.area_exits),
                'locked': len(self.locked_references)}
