"""Small native line icons, sharp at the panel's actual resolution."""
import math
import pygame


def tool_icon(s, name, box, colour):
    x,y=box.center
    def line(points):pygame.draw.lines(s,colour,False,[(x+a,y+b) for a,b in points],2)
    def rect(a,b,w,h):pygame.draw.rect(s,colour,(x+a,y+b,w,h),2,border_radius=2)
    def circle(a,b,r):pygame.draw.circle(s,colour,(x+a,y+b),r,2)
    if name=='Port Info':
        rect(-9,-6,18,13)
        for a in (-5,0,5):line([(a,-2),(a,2)])
    elif name=='Cable Test':
        rect(-6,-9,12,11);line([(-3,2),(-3,8),(7,8),(7,3)])
        for a in (-3,0,3):line([(a,-6),(a,-3)])
    elif name in ('Network Scan','DHCP Test'):
        rect(-3,-9,6,6);line([(0,-3),(0,2),(-8,2),(-8,6)]);line([(0,2),(8,2),(8,6)])
        rect(-11,5,6,5);rect(5,5,6,5)
    elif name=='Duplicate IP':rect(-9,-7,12,11);rect(-2,-1,12,10)
    elif name=='Connectivity':
        circle(0,0,10);line([(-9,0),(9,0)]);pygame.draw.ellipse(s,colour,(x-4,y-10,8,20),1)
    elif name=='Ping':line([(-11,1),(-6,1),(-3,-7),(1,8),(5,-3),(7,1),(11,1)])
    elif name=='Traceroute':
        line([(-8,7),(-8,-5),(5,-5),(5,6)])
        for a,b in ((-8,7),(-8,-5),(5,-5),(5,6)):pygame.draw.circle(s,colour,(x+a,y+b),3)
    elif name=='DNS Lookup':
        for b in (-8,-1,6):rect(-9,b,18,6);pygame.draw.circle(s,colour,(x+5,y+b+3),1)
    elif name=='Speed Test':
        pygame.draw.arc(s,colour,(x-10,y-9,20,20),0,math.pi,2);line([(0,3),(6,-5)]);circle(0,3,2)
    elif name=='MTU / Path MTU':
        rect(-5,-6,10,13);line([(-11,0),(-6,0)]);line([(6,0),(11,0)]);line([(-8,-3),(-11,0),(-8,3)]);line([(8,-3),(11,0),(8,3)])
    elif name=='Port Scan':
        circle(-2,-2,7);line([(3,4),(10,10)]);line([(-5,-2),(1,-2)]);line([(-2,-5),(-2,1)])
    elif name=='Capture':
        rect(-9,-8,15,14);line([(-5,10),(10,10),(10,-3)]);line([(-6,-3),(2,-3)]);line([(-6,1),(0,1)])
    elif name=='Wake-on-LAN':
        pygame.draw.arc(s,colour,(x-9,y-8,18,18),-.8,math.pi+.8,2);line([(0,-10),(0,1)])
    elif name=='Wi-Fi':
        for r in (5,9,13):pygame.draw.arc(s,colour,(x-r,y-r//2,2*r,2*r),.65,2.5,2)
        pygame.draw.circle(s,colour,(x,y+8),2)
    elif name=='Bluetooth':line([(-6,-6),(6,5),(0,10),(0,-10),(6,-5),(-6,6)])
    elif name=='Interfaces':
        rect(-6,-4,12,10);line([(-3,-9),(-3,-4)]);line([(3,-9),(3,-4)]);line([(0,6),(0,11)])
    else:
        circle(0,0,7);circle(0,0,2)
        for i in range(8):
            a=i*math.pi/4
            line([(round(math.cos(a)*7),round(math.sin(a)*7)),(round(math.cos(a)*11),round(math.sin(a)*11))])
