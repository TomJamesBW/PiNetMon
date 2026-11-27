from .. import theme as T
from ..widgets import PagedLogView
from .base import Screen


class ResultDetailScreen(Screen):
    def __init__(self,app,item):
        self.item=item
        super().__init__(app)

    def build(self):
        self.title=self.item['title']
        self.log=self.add(PagedLogView((8,self.hdr+8,self.W-16,self.H-self.hdr-16),size=13))
        self.log.follow=False
        value=self.item['value'] or ' → '.join(self.item.get('nodes') or [])
        self.log.append(value,self.item['colour'])
        self.log.append('')
        self.log.append(self.item.get('detail',''),T.FG)
        for key in ('stages',):
            if self.item.get(key):
                self.log.append(str(self.item[key]),T.DIM)
