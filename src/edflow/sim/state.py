from dataclasses import dataclass, field
from typing import Literal
@dataclass(frozen=True)
class WaitingInfo:
    id:int; level:object; stage:Literal['triage','doctor','fast_track','bed']; waited:float; stable:bool; simple_case:bool; over_target:bool
@dataclass(frozen=True)
class EDState:
    now:float; hour:int; occupancy:dict[str,tuple[int,int]]; waiting:tuple[WaitingInfo,...]; boarders:tuple[int,...]; triage_delay_recent:float; arrivals_last_hour:int; door_to_doctor_recent:dict[str,float|None]; flex_free:dict[str,int]; lent:tuple[str,...]; team_triage_on:bool; extra_triage_posts:int
@dataclass(frozen=True)
class PatientDecision:
    placement:Literal['SAUV','BOX','FAST_TRACK']; score:float=0.; reason:str=''
@dataclass(frozen=True)
class Move:
    kind:Literal['open_triage_post','close_triage_post','to_fast_track','team_triage_on','team_triage_off','move_boarders','lend_bed','return_bed']; patient_ids:tuple[int,...]=(); params:dict=field(default_factory=dict); reason:str=''; triggers:tuple[str,...]=()
UNITS=('REG','TRIAGE','SAUV','BOX','FAST_TRACK','OBS','UHCD','USR','WARD_OVERFLOW')
