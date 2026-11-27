"""Paging and overflow popups preserve navigation, live jobs and actions."""
import os
os.environ['SDL_VIDEODRIVER']='dummy'
import tempfile
import unittest
from unittest.mock import patch
import pygame
pygame.font.init()
from netmon.app import App
from netmon.config import Config
from netmon.display import HeadlessDisplay
from netmon.screens.base import Screen
from netmon.widgets import Button, PagedGrid, PagedLogView, text, capture_overflow
from netmon import theme as T


FULL='ACCESS-SWITCH-SECOND-FLOOR-CABINET-PORT-24.example.local'

class ExampleScreen(Screen):
    title='Example'
    def build(self):
        self.activated=0
        self.test=object()
        self.button=self.add(Button((10,150,120,34),FULL,self.activate,font_size=13))
    def activate(self):self.activated+=1
    def draw_body(self,s):
        text(s,FULL,(10,75),14,T.FG,max_w=90)

class UiPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.status=patch.object(App,'_status_loop',lambda self:None);self.status.start();self.addCleanup(self.status.stop)
        self.app=App(Config(self.tmp.name+'/config'),HeadlessDisplay((480,320)))
        self.screen=ExampleScreen(self.app);self.app.push(self.screen);self.app.render()
    def tap(self,point):
        x,y=point
        self.app.handle(('down',x,y,x,y));self.app.handle(('up',x,y,x,y))
    def test_clipped_value_opens_modal_with_full_text(self):
        region=next(r for r,v in self.app.overflow_regions if v==FULL)
        test=self.screen.test
        self.tap(region.center)
        self.assertIsNotNone(self.app.popup)
        self.assertEqual(self.app.popup.log.src[0][0],FULL)
        self.assertIs(self.screen.test,test)
        self.app.render()
        self.tap(self.app.popup.close.rect.center)
        self.assertIsNone(self.app.popup)
        self.assertIs(self.app.stack[-1],self.screen)
    def test_button_action_deferred_until_explicit_open(self):
        self.tap(self.screen.button.rect.center)
        self.assertEqual(self.screen.activated,0)
        self.assertIsNotNone(self.app.popup.open)
        self.tap(self.app.popup.open.rect.center)
        self.assertEqual(self.screen.activated,1)
        self.assertIsNone(self.app.popup)
    def test_close_never_runs_original_action(self):
        self.tap(self.screen.button.rect.center)
        self.tap(self.app.popup.close.rect.center)
        self.assertEqual(self.screen.activated,0)
    def test_drag_does_not_open_popup(self):
        self.app.handle(('down',15,80,15,80))
        self.app.handle(('move',15,110,15,110))
        self.app.handle(('up',15,80,15,80))
        self.assertIsNone(self.app.popup)
    def test_short_values_are_not_registered(self):
        regions=[];surface=pygame.Surface((200,100))
        capture_overflow(surface,regions)
        text(surface,'Short',(5,5),12,max_w=100)
        capture_overflow()
        self.assertEqual(regions,[])
    def test_only_visible_clipped_text_can_be_tapped(self):
        regions=[];surface=pygame.Surface((200,100));surface.set_clip((0,0,100,30))
        capture_overflow(surface,regions)
        text(surface,FULL,(0,60),12,max_w=40)
        capture_overflow()
        self.assertEqual(regions,[])
    def test_grid_changes_pages_without_scrolling(self):
        selected=[]
        grid=PagedGrid((8,90,464,210),lambda *a:None,selected.append,columns=2)
        grid.set_items(list(range(15)))
        self.assertGreater(grid.pages(),1)
        initial=list(grid.boxes())
        grid.turn(1)
        self.assertNotEqual(initial[0][0],list(grid.boxes())[0][0])
        page=grid.page
        grid.set_items(list(range(16)))
        self.assertEqual(grid.page,page)
        for _ in range(20):grid.turn(1)
        self.assertEqual(grid.page,grid.pages()-1)
    def test_raw_pages_show_all_long_text(self):
        log=PagedLogView((10,50,460,240),size=12)
        log.follow=False
        full=' '.join('token'+str(i) for i in range(300))
        log.append(full)
        self.assertGreater(log.max_top(),0)
        before=log.top;log.turn(1)
        self.assertGreater(log.top,before)
        self.assertEqual(' '.join(x for x,c in log.src),full)

if __name__=='__main__':unittest.main()
