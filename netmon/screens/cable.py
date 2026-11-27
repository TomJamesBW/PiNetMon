"""Four-pair diagnostic panel with a separate RAW evidence page."""
import pygame
from .. import netutil as N, theme as T
from ..tools import cable as C
from ..widgets import Button, LogView, text
from .base import Screen


class CableScreen(Screen):
    title = 'Cable Test'

    def build(self):
        self.job = None
        self.idx = 0
        self.ifc = next((d["name"] for d in N.list_ifaces() if d.get("driver")=="bcmgenet"),self.iface)
        self.raw = False
        self.nvps = [('Cat5e',69),('Cat6',72),('Cat6A',76)]
        self.nvp_index = next((i for i,x in enumerate(self.nvps) if x[1]==self.cfg.get('cable_nvp',69)),0)
        m, y = 8, self.hdr+6
        width = (self.W-4*m)//3
        self.b_nvp = self.add(Button((m,y,width,34),'',self.cycle_nvp,style='chip',font_size=12))
        self.b_view = self.add(Button((2*m+width,y,width,34),'RAW',self.toggle_view,style='chip',font_size=12))
        self.b_go = self.add(Button((3*m+2*width,y,width,34),'Test cable',self.start,style='primary',font_size=12))
        self.body = pygame.Rect(m,y+64,self.W-2*m,self.H-y-64-27)
        self.log = self.add(LogView(self.body, size=11))
        self.log.visible = False
        self.log.append('Pi 4 onboard Ethernet only. Test interrupts the link. Disconnect the far end for cleaner distance readings.',T.WARN)
        self._labels()

    def _labels(self):
        name,nvp=self.nvps[self.nvp_index]
        self.b_nvp.label=f'{name} · {nvp}%'

    def cycle_nvp(self):
        if self.job and self.job.running:
            return
        self.nvp_index=(self.nvp_index+1)%len(self.nvps)
        self.cfg.set('cable_nvp',self.nvps[self.nvp_index][1])
        self._labels()

    def toggle_view(self):
        self.raw=not self.raw
        self.log.visible=self.raw
        self.b_view.label='Pairs' if self.raw else 'RAW'

    def start(self):
        if self.job and self.job.running:
            self.job.stop()
            return
        self.test_iface=self.ifc
        self.test_nvp=self.nvps[self.nvp_index][1]
        self.log.clear()
        self.idx=0
        self.job=N.ThreadJob(C.run,self.test_iface,self.test_nvp)

    def on_exit(self):
        if self.job and self.job.running:
            self.job.stop()

    def update(self):
        if not self.job:
            return False
        lines=self.job.lines[self.idx:]
        self.log.extend(lines)
        self.idx+=len(lines)
        running=self.job.running
        label='Stop' if running else 'Test cable'
        changed=bool(lines) or self.b_go.label!=label
        self.b_go.label=label
        self.b_go.style='stop' if running else 'primary'
        self.b_nvp.enabled=not running
        return changed

    def draw_body(self,s):
        job=self.job
        summary=self.ifc+' · '+getattr(job,'summary','Pi 4 onboard · test interrupts link')
        text(s,summary,(8,self.hdr+45),11,T.WARN if job and getattr(job,'restore_error','') else T.DIM,max_w=self.W-16)
        footer=f'Results at {self.test_nvp}% NVP · estimated reflection distance' if getattr(job,'pairs',[]) and hasattr(self,'test_nvp') else 'Experimental · estimated reflection distance'
        text(s,footer,(8,self.H-18),10,T.DIM,max_w=self.W-16)
        if self.raw:
            return
        pairs=getattr(job,'pairs',[])
        gap=8
        w=(self.body.w-gap)//2
        h=(self.body.h-gap)//2
        for i,letter in enumerate('ABCD'):
            p=next((p for p in pairs if p['pair']==letter),None)
            status=p['status'] if p else ('Testing' if job and job.running else 'Not measured')
            col=T.GOOD if status=='OK' else T.BAD if status in ('Open','Short','Cross-short') else T.DIM
            r=pygame.Rect(self.body.x+(i%2)*(w+gap),self.body.y+(i//2)*(h+gap),w,h)
            pygame.draw.rect(s,T.PANEL,r,border_radius=10)
            pygame.draw.rect(s,col,r,1,border_radius=10)
            text(s,f'PAIR {letter}',(r.x+10,r.y+7),10,T.DIM,True)
            text(s,status,(r.x+10,r.y+25),16,col,True,max_w=r.w-20)
            distance=p.get('distance') if p else None
            label=f'~ {distance:.1f} m to reflection' if distance is not None else 'Distance not measured'
            text(s,label,(r.x+10,r.bottom-22),11,T.DIM,max_w=r.w-20)
