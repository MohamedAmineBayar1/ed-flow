import math, random, simpy
from edflow.model.arrivals import arrival_rate_per_hour
from edflow.model.patient import PatientGenerator,PatientRecord
from edflow.model.triage import Level
from edflow.sim.events import Event,EventLog
from edflow.sim.beds import BedPool
from edflow.sim.state import EDState,WaitingInfo,UNITS
from edflow.policy.fixed import FixedRulesPolicy
class EDSimulation:
 def __init__(self,config,scenario,policy,seed):
  self.config=config; self.scenario=scenario; self.env=simpy.Environment(); self.log=EventLog(); self.records={}; self._cursor=0
  self.arrng=random.Random(seed); self.rng=random.Random(seed+0x5eed); self.gen=PatientGenerator(config,self.arrng); self.policy=policy or FixedRulesPolicy(config,random.Random(seed+100))
  c=config.capacities; st=config.staff; co=scenario.capacity_overrides if scenario else {}; so=scenario.staff_overrides if scenario else {}
  self.pools={n:BedPool(self.env,n,co.get(n,getattr(c,n,0))) for n in ('registration','sauv','box','fast_track','obs')}
  self.triage=BedPool(self.env,'triage',0); self.doctors=BedPool(self.env,'doctors',0); self.faststaff=BedPool(self.env,'faststaff',0)
  self._shift(0); self._unit_counts={u:0 for u in UNITS}; self._arrivals=[]; self.env.process(self._arrival_loop())
 @property
 def now(self): return self.env.now
 def _shift(self,t):
  night=(int(t)//60)%24<7 or (int(t)//60)%24>=19; so=self.scenario.staff_overrides if self.scenario else {}; ca=self.scenario.capacity_overrides if self.scenario else {}
  self.triage.capacity=ca.get('triage_night' if night else 'triage_day',so.get('triage_night' if night else 'triage_day',getattr(self.config.capacities,'triage_night' if night else 'triage_day')))
  self.doctors.capacity=so.get('doctors_night' if night else 'doctors_day',getattr(self.config.staff,'doctors_night' if night else 'doctors_day'))
 def _emit(self,kind,pid,**data): self.log.emit(Event(self.now,kind,pid,data))
 def _enter(self,pid,unit):
  r=self.records[pid]; r.units.append((unit,self.now,None)); self._unit_counts[unit]+=1; self._emit('unit_enter',pid,unit=unit)
 def _leave(self,pid,unit):
  r=self.records[pid]
  for i in range(len(r.units)-1,-1,-1):
   u,a,b=r.units[i]
   if u==unit and b is None: r.units[i]=(u,a,self.now); break
  self._unit_counts[unit]-=1; self._emit('unit_exit',pid,unit=unit)
 def _arrival_loop(self):
  pid=0
  while True:
   h=(int(self.now)//60)%24; self._shift(self.now); mult=(self.scenario.arrival_multiplier*self.scenario.hourly_multiplier.get(h,1)) if self.scenario else 1
   rate=arrival_rate_per_hour(h,self.config,mult)/60
   dt=self.arrng.expovariate(rate) if rate>0 else 60
   yield self.env.timeout(min(dt,60-(self.now%60)))
   if dt < 60-(self.now%60)+1e-8:
    p=self.gen.make(pid,self.now,self.scenario.mix if self.scenario else None); self.records[pid]=PatientRecord(p); self._arrivals.append(self.now); self._emit('arrival',pid,level=p.level.value); self.env.process(self._patient(pid)); pid+=1
 def _patient(self,pid):
  p=self.records[pid].patient; r=self.records[pid]
  if p.level is Level.L1:
   self._enter(pid,'SAUV'); yield from self._care(pid,'SAUV'); return
  yield self.pools['registration'].request(pid,lambda x:0); self._enter(pid,'REG'); yield self.env.timeout(self.rng.triangular(*self.config.durations.registration)); self._leave(pid,'REG'); self.pools['registration'].release(pid)
  q=self.triage.request(pid,lambda x:0); r.triage_start=self.now; self._enter(pid,'TRIAGE'); yield q; yield self.env.timeout(self.rng.triangular(*self.config.durations.triage)); self._leave(pid,'TRIAGE'); self.triage.release(pid); r.triage_end=self.now
  decision=self.policy.on_arrival(p,self.snapshot()); unit=decision.placement; self._enter(pid,unit); self._emit('placement',pid,placement=unit)
  if unit=='FAST_TRACK':
   yield self.pools['fast_track'].request(pid,lambda x:0); yield self.faststaff.request(pid,lambda x:0); r.doctor_first=self.now; yield self.env.timeout(self.rng.triangular(*self.config.durations.fast_track)); self.faststaff.release(pid); self.pools['fast_track'].release(pid); self._leave(pid,unit)
  else: yield from self._care(pid,unit)
  r.departed=self.now; self._emit('departure',pid)
 def _care(self,pid,unit):
  r=self.records[pid]; p=r.patient; bed=self.pools[unit.lower()]; yield bed.request(pid,lambda x:0); yield self.doctors.request(pid,lambda x:0); r.doctor_first=self.now
  self._emit('doctor_start',pid,unit=unit); yield self.env.timeout(self.rng.lognormvariate(math.log(self.config.durations.consult_mean)-self.config.durations.consult_sigma**2/2,self.config.durations.consult_sigma)); self.doctors.release(pid); bed.release(pid); self._leave(pid,unit)
 def step(self,until):
  start=len(self.log.all); self.env.run(until=until); return self.log.since(start)
 def snapshot(self):
  waiting=[]
  for pid,r in self.records.items():
   if r.triage_start is None and r.patient.level is not Level.L1: waiting.append(WaitingInfo(pid,r.patient.level,'triage',self.now-r.patient.arrival,r.patient.stable,r.patient.simple_case,False))
  occ={u:(self._unit_counts[u],getattr(self.config.capacities,u.lower(),0)) for u in UNITS}
  return EDState(self.now,(int(self.now)//60)%24,occ,tuple(waiting),(),0.,sum(self.now-60<=x<=self.now for x in self._arrivals),{}, {},(),False,0)
def run_simulation(config,scenario=None,policy=None,seed=1):
 sim=EDSimulation(config,scenario,policy,seed); sim.step(config.sim.days*1440); return sim
