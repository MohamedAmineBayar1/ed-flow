import random
from edflow.model.triage import Level,RANK
from edflow.sim.state import PatientDecision
class FixedRulesPolicy:
 name='fixed'; supervise_interval=None
 def __init__(self,config,rng=None): self.config=config; self.rng=rng or random.Random(1)
 def on_arrival(self,p,s):
  if p.level is Level.L1 or (p.level is Level.L2 and (not p.stable or self.rng.random()<self.config.probabilities.p_sauv_l2)): place='SAUV'
  elif p.level is Level.L5 or (p.level is Level.L4 and p.simple_case): place='FAST_TRACK'
  else: place='BOX'
  return PatientDecision(place,0,'fixed rules')
 def priority(self,p,waited,s): return -(RANK[p.level]*1e6+p.arrival)
 def supervise(self,s,trigger): return []
