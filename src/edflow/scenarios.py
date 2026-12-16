from dataclasses import dataclass, field
@dataclass(frozen=True)
class Scenario:
    name:str='default'
    arrival_multiplier:float=1.
    hourly_multiplier:dict[int,float]=field(default_factory=dict)
    mix:object|None=None
    capacity_overrides:dict[str,int]=field(default_factory=dict)
    staff_overrides:dict[str,int]=field(default_factory=dict)
    bursts:tuple=()
    imaging_multiplier:float=1.
    imaging_window:tuple|None=None
    ward_release_multiplier:float=1.
