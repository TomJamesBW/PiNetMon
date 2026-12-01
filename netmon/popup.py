"""Full text overlay; background tests and both view positions remain intact."""
import pygame
from . import theme as T
from .theme import P
from .widgets import Button, ListView, PagedGrid, PagedLogView, text


def activation(widget,x,y):
    if isinstance(widget,Button):
        return widget.on_tap if widget.enabled else None
    if isinstance(widget,ListView) and widget.on_tap:
        index=widget._index(y)
        if index is not None:
            item=widget.items[index]
            return lambda:widget.on_tap(item)
    if isinstance(widget,PagedGrid) and widget.on_tap:
        for index,rect in widget.boxes():
            if rect.collidepoint(x,y):
                item=widget.items[index]
                return lambda:widget.on_tap(item)
    return None


class TextPopup:
    def __init__(self,app,value,action=None,source=None):
        self.app,self.action,self.source=app,action,source
        margin=P(18) if app.W>app.H else P(12)
        self.rect=pygame.Rect(margin,P(24),app.W-2*margin,app.H-P(48))
        r=self.rect
        self.log=PagedLogView((r.x+P(12),r.y+P(42),r.w-P(24),r.h-P(98)),size=13)
        self.log.follow=False
        self.log.append(value,T.FG)
        height=min(app.H-P(48),max(P(178),len(self.log.wrapped)*self.log.lh+P(135)))
        self.rect=pygame.Rect(margin,(app.H-height)//2,app.W-2*margin,height)
        r=self.rect
        self.log=PagedLogView((r.x+P(12),r.y+P(42),r.w-P(24),r.h-P(98)),size=13)
        self.log.follow=False
        self.log.append(value,T.FG)
        width=(r.w-P(32))//2 if action else r.w-P(24)
        self.close=Button((r.x+P(12),r.bottom-P(44),width,P(32)),'Close',self.dismiss,style='primary',font_size=13)
        self.open=Button((r.right-width-P(12),r.bottom-P(44),width,P(32)),'Open item',self.proceed,style='normal',font_size=13) if action else None
        self.captured=None

    def dismiss(self):
        self.app.popup=None
        self.app.dirty=True

    def proceed(self):
        self.dismiss()
        if self.action and self.app.stack and self.app.stack[-1] is self.source:
            self.action()

    def draw(self,s):
        shade=pygame.Surface(s.get_size(),pygame.SRCALPHA);shade.fill((0,0,0,175));s.blit(shade,(0,0))
        pygame.draw.rect(s,T.PANEL,self.rect,border_radius=P(10))
        pygame.draw.rect(s,T.BORDER,self.rect,1,border_radius=P(10))
        text(s,'Full text',(self.rect.x+P(12),self.rect.y+P(12)),15,T.FG,True)
        self.log.draw(s);self.close.draw(s)
        if self.open:self.open.draw(s)

    def touch(self,ev):
        kind,x,y=ev[:3]
        widgets=[self.close]+([self.open] if self.open else [])+[self.log]
        if kind=='down':
            self.captured=next((w for w in widgets if w.touch(kind,x,y)),None)
        elif self.captured:
            self.captured.touch(kind,x,y)
            if kind=='up':self.captured=None
