"""Structured cards reserve space for their badges before drawing detail text."""
import os
os.environ['SDL_VIDEODRIVER']='dummy'
import unittest
from unittest.mock import patch
import pygame
pygame.font.init()
from netmon import theme as T
from netmon.screens import resultviews as V
from netmon.widgets import ellipsize


class ResultCardLayoutTests(unittest.TestCase):
    def render(self, item, width, height):
        surface=pygame.Surface((480,480))
        drawn=[]
        original=V.text
        def capture(*args,**kwargs):
            rect=original(*args,**kwargs)
            drawn.append((args[1],rect))
            return rect
        with patch.object(V,'text',side_effect=capture):
            V.ResultViews.render_result_card(None,surface,pygame.Rect(8,8,width,height),item,False)
        return drawn

    def test_stage_labels_fit_and_never_overlap_caption(self):
        labels=['DISCOVER','OFFER','REQUEST','ACK']
        item=V.card('DHCP CONVERSATION',detail='Discover only: REQUEST / ACK not run',
                    stages=[(label,T.GOOD) for label in labels])
        for width in (232,304):
            for height in (64,72,96,140):
                drawn=self.render(item,width,height)
                badges=[r for label,r in drawn if label in labels]
                self.assertEqual(len(badges),4)
                for i,rect in enumerate(badges):
                    self.assertLessEqual(rect.bottom,8+height)
                    self.assertEqual(ellipsize(T.font(10,True),labels[i],(width-26)//2-6),labels[i])
                    for other in badges[i+1:]:self.assertFalse(rect.colliderect(other))
                details=[r for label,r in drawn if label==item['detail']]
                for detail in details:
                    for badge in badges:self.assertFalse(detail.colliderect(badge))
                self.assertEqual(bool(details),height>=96)

    def test_connected_path_caption_stays_below_nodes(self):
        item=V.card('CONNECTED PATH',detail='Port Gi1/0/24',nodes=('Pi eth0','Access switch'))
        drawn=self.render(item,232,64)
        detail=next(r for label,r in drawn if label==item['detail'])
        for label,rect in drawn:
            if label in item['nodes']:self.assertFalse(rect.colliderect(detail))

if __name__=='__main__':unittest.main()
