from .. import theme as T
from ..theme import P
from ..widgets import PagedLogView, nice_title
from .base import Screen


class ResultDetailScreen(Screen):
    def __init__(self,app,item):
        self.item=item
        super().__init__(app)

    def build(self):
        self.title=nice_title(self.item['title'])
        self.log=self.add(PagedLogView((P(8),self.hdr+P(8),self.W-P(16),self.H-self.hdr-P(16)),size=13))
        self.log.follow=False
        value=self.item['value'] or ' → '.join(self.item.get('nodes') or [])
        self.log.append(value,self.item['colour'])
        self.log.append('')
        self.log.append(self.item.get('detail',''),T.FG)
        if self.item.get("expected") is not None:
            self.log.append("Expected: "+str(self.item["expected"]),T.HEAD)
        if self.item.get("evidence"):
            self.log.append("")
            self.log.append("Diagnostic evidence",T.HEAD)
            self.log.append(self.item["evidence"],T.FG)
        for key in ('stages',):
            if self.item.get(key):
                self.log.append(str(self.item[key]),T.DIM)
