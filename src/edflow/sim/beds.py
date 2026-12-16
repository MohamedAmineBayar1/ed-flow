import simpy
class BedPool:
 def __init__(self,env,name,capacity): self.env=env; self.name=name; self.capacity=capacity; self.active={}; self.queue=[]
 @property
 def used(self): return len(self.active)
 @property
 def waiting(self): return [x[0] for x in self.queue]
 def request(self,patient_id,priority_fn):
  e=self.env.event(); item=[patient_id,priority_fn,e]; self.queue.append(item); self._serve(priority_fn); return e
 def _serve(self,fn):
  while self.queue and self.used<max(0,self.capacity):
   item=max(self.queue,key=lambda x:(x[1](x[0]),-self.queue.index(x))); self.queue.remove(item); self.active[item[0]]=True; item[2].succeed()
 def release(self,patient_id):
  self.active.pop(patient_id,None)
  if self.queue: self._serve(self.queue[0][1])
