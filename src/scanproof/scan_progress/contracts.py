from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class rescan_ScanMark:
    reference: str
    revision: int
    units: int
    position: int | None
    area: str
    marked_at: str

    def public(self):
        return {'reference': self.reference, 'revision': self.revision, 'units': self.units,
                'position': self.position, 'area': self.area, 'marked_at': self.marked_at}
