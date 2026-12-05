"""Four-pair diagnostic panel with a separate RAW evidence page."""
import pygame
from .. import netutil as N, theme as T
from ..theme import P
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
        m, y = P(8), self.hdr+P(6)
        width = (self.W-4*m)//3
        self.b_nvp = self.add(Button((m,y,width,P(34)),'',self.cycle_nvp,style='chip',font_size=12))
        self.b_view = self.add(Button((2*m+width,y,width,P(34)),'RAW',self.toggle_view,style='chip',font_size=12))
        self.b_view.segments = (('Pairs','Raw'),0)
        self.b_go = self.add(Button((3*m+2*width,y,width,P(34)),'Test cable',self.start,style='primary',font_size=12))
        self.body = pygame.Rect(m,y+P(64),self.W-2*m,self.H-y-P(64)-P(27))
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
        self.b_view.segments=(('Pairs','Raw'),1 if self.raw else 0)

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
        verdict=getattr(job,'verdict',None)
        reason=getattr(job,'reason','') if job and not job.running else ''
        if verdict:
            col={'pass':T.GOOD,'fail':T.BAD}.get(verdict['kind'],T.WARN)
            text(s,verdict['headline'],(P(8),self.hdr+P(38)),13,col,True,max_w=self.W-P(16))
            text(s,verdict['detail'],(P(8),self.hdr+P(53)),10,T.DIM,max_w=self.W-P(16))
        elif reason:
            text(s,'Not measured',(P(8),self.hdr+P(38)),13,T.WARN,True,max_w=self.W-P(16))
            text(s,reason,(P(8),self.hdr+P(53)),10,T.DIM,max_w=self.W-P(16))
        else:
            summary=self.ifc+' · '+getattr(job,'summary','Pi 4 onboard · test interrupts link')
            text(s,summary,(P(8),self.hdr+P(45)),11,T.WARN if job and getattr(job,'restore_error','') else T.DIM,max_w=self.W-P(16))
        footer=f'Results at {self.test_nvp}% NVP · estimated reflection distance' if getattr(job,'pairs',[]) and hasattr(self,'test_nvp') else 'Experimental · estimated reflection distance'
        footer_col=T.DIM
        if job and getattr(job,'link_note',''):
            footer=job.link_note
            ok=getattr(job,'link_ok',True)
            footer_col=T.DIM if ok is None else T.GOOD if ok else T.WARN
        if job and getattr(job,'restore_error',''):
            footer='Link recovery needs attention: '+job.restore_error
            footer_col=T.WARN
        text(s,footer,(P(8),self.H-P(18)),10,footer_col,max_w=self.W-P(16))
        if self.raw:
            return
        pairs=getattr(job,'pairs',[])
        notes=verdict['notes'] if verdict else {}
        gap=P(8)
        w=(self.body.w-gap)//2
        h=(self.body.h-gap)//2
        for i,letter in enumerate('ABCD'):
            p=next((p for p in pairs if p['pair']==letter),None)
            status=p['status'] if p else ('Testing' if job and job.running else 'Not measured')
            label,kind=notes.get(letter,(status,None))
            if kind is None:
                kind='pass' if status=='OK' else 'fail' if status in ('Open','Short','Cross-short') else None
            col={'pass':T.GOOD,'fail':T.BAD,'warn':T.WARN}.get(kind,T.DIM)
            r=pygame.Rect(self.body.x+(i%2)*(w+gap),self.body.y+(i//2)*(h+gap),w,h)
            pygame.draw.rect(s,T.PANEL,r,border_radius=P(7))
            pygame.draw.rect(s,col,(r.x+P(4),r.y+P(8),P(3),r.h-P(16)),border_radius=P(2))
            text(s,f'Pair {letter}',(r.x+P(13),r.y+P(6)),11,T.DIM)
            verdict_kind=T.status_kind(col)
            if verdict_kind:
                from ..icons import draw_glyph
                draw_glyph(s,'✓' if verdict_kind=='pass' else '✗',pygame.Rect(r.right-P(22),r.y+P(8),P(13),P(12)),col)
            text(s,label,(r.x+P(13),r.y+P(26)),18,col if verdict_kind else T.FG,True,max_w=r.w-P(24))
            distance=p.get('distance') if p else None
            if distance is not None:
                where='≈ {:.1f} m (cable end)'.format(distance) if label=='Reaches end' else f'at ~ {distance:.1f} m'
            else:
                where='Distance needs far end unplugged' if label=='Terminated' else 'Distance not measured'
            text(s,where,(r.x+P(13),r.bottom-P(23)),11,T.DIM,max_w=r.w-P(24))
