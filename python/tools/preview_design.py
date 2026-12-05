"""Render review PNGs with synthetic data. Does not build or modify the PDF."""
import os
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT.parent/'output/design-review'
OUT.mkdir(parents=True,exist_ok=True)
with patch.object(sys,'argv',['make_screenshots.py',str(OUT)]):
    fixtures=runpy.run_path(str(ROOT/'tools/make_screenshots.py'))
from netmon.screens.menu import MenuScreen
from netmon.screens.cable import CableScreen
from netmon.screens.portinfo import PortInfoScreen
import pygame

def save(app,name):
    app.render();pygame.image.save(app.display.frame,str(OUT/(name+'.png')))

for size,label in [((480,320),'landscape'),((320,480),'portrait')]:
    app=fixtures['new_app'](size)
    menu=MenuScreen(app);app.push(menu)
    for page in range(4):
        menu.select_tab(page);save(app,f'{label}-menu-{page+1}')
    screen=PortInfoScreen(app);screen.scan=fixtures['port_info_scan']();screen.on_enter=lambda:None
    original_summary=screen.scan.summary
    def long_summary(fn=original_summary):
        summary=fn();summary['name']='ACCESS-SWITCH-SECOND-FLOOR-CABINET-02';return summary
    screen.scan.summary=long_summary
    app.push(screen);screen.update();screen.refresh_result_views();save(app,f'{label}-port-info')
    hit=next(((r,value) for r,value in app.overflow_regions if 'ACCESS-' in value),None)
    if hit:
        x,y=hit[0].center
        app.handle(('down',x,y,x,y));app.handle(('up',x,y,x,y))
        save(app,f'{label}-full-text-popup')
        app.popup.dismiss()
    screen.toggle_result_view();save(app,f'{label}-raw')
    app.pop()
    screen=CableScreen(app)
    screen.job=SimpleNamespace(running=False,summary='Sample results · simulated data',restore_error='',lines=[],pairs=[
        dict(pair='A',status='OK',distance=None),dict(pair='B',status='Open',distance=12.4),
        dict(pair='C',status='Short',distance=0.8),dict(pair='D',status='Unknown',distance=None)])
    app.push(screen);save(app,f'{label}-cable')
print(OUT)
