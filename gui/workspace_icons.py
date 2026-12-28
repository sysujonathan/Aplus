"""Native equivalents of the chart's existing thin-line SVG symbols.

Only display assets: no browser, font glyph substitution or new drawing engine.
Coordinates use the same 24px grid as index.html; Pillow supersamples for DPI.
"""
from PIL import Image, ImageDraw, ImageTk


LINES = {
    'fixedVolumeProfile': [[(3,4),(3,20)],[(20,4),(20,20)],[(5,7),(13,7)],[(5,12),(17,12)],[(5,17),(11,17)]],
    'anchoredVolumeProfile': [[(3,4),(3,20)],[(6,7),(15,7)],[(6,12),(20,12)],[(6,17),(13,17)]],
    'anchoredVwap': [[(3,19),(8,14),(13,9),(20,7)],[(3,16),(3,22)],[(1,19),(6,19)]],
    'candle': [[(7,2),(7,6)],[(7,14),(7,22)],[(4,6),(10,6),(10,14),(4,14),(4,6)],
               [(17,2),(17,9)],[(17,17),(17,22)],[(14,9),(20,9),(20,17),(14,17),(14,9)]],
    'chartArea': [[(3,19),(8,12),(13,15),(20,6),(20,19),(3,19)]],
    'chartLine': [[(3,19),(9,9),(15,13),(21,4)]],
    'indicators': [[(3,12),(9,5),(15,8),(21,3)],[(3,20),(3,16),(7,16),(7,20)],
                   [(10,20),(10,13),(14,13),(14,20)],[(17,20),(17,11),(21,11),(21,20)],[(2,21),(22,21)]],
    'alert': [[(10,7),(10,12),(13,14)],[(2,5),(5,2)],[(16,2),(20,5)],[(18,13),(18,22)],[(13,18),(23,18)]],
    'replay': [[(11,5),(4,12),(11,19),(11,5)],[(21,5),(14,12),(21,19),(21,5)]],
    'undo': [[(9,6),(3,11),(9,16)],[(4,11),(14,11),(18,13),(21,18)]],
    'redo': [[(15,6),(21,11),(15,16)],[(20,11),(10,11),(6,13),(3,18)]],
    'compare': [[(12,6),(12,18)],[(6,12),(18,12)]],
    'camera': [[(3,6),(8,6),(10,3),(15,3),(17,6),(21,6),(21,20),(3,20),(3,6)]],
    'search': [[(16,16),(22,22)],[(12,2),(7,11),(12,11),(10,18),(17,8),(12,8),(14,2)]],
    'settings': [[(7,3),(17,3),(22,12),(17,21),(7,21),(2,12),(7,3)]],
    'fullscreen': [[(9,4),(4,4),(4,9)],[(15,4),(20,4),(20,9)],[(20,15),(20,20),(15,20)],[(9,20),(4,20),(4,15)]],
    'restore': [[(4,9),(9,9),(9,4)],[(15,4),(15,9),(20,9)],[(20,15),(15,15),(15,20)],[(9,20),(9,15),(4,15)]],
    'idea': [[(8,17),(8,15),(5,11),(5,7),(8,4),(12,3),(16,4),(19,7),(19,11),(16,15),(16,17),(8,17)],
             [(9,20),(15,20)],[(10,22),(14,22)]],
    'sidebar': [[(4,4),(20,4),(20,20),(4,20),(4,4)],[(15,4),(15,20)],[(16.5,8),(18.5,8)],[(16.5,12),(18.5,12)]],
    'cross': [[(12,2),(12,9)],[(12,15),(12,22)],[(2,12),(9,12)],[(15,12),(22,12)]],
    'cursor-arrow': [[(5,3),(8,21),(12,15),(19,13),(5,3)]],
    'cursor-eraser': [[(4,15),(13,4),(20,10),(11,21),(7,21),(4,15)],[(9,9),(16,15)]],
    'trend': [[(5,19),(19,5)]],
    'ray': [[(5,12),(22,12)]],
    'horizontal': [[(2,12),(22,12)]], 'vertical': [[(12,2),(12,22)]], 'crossLine': [[(2,12),(22,12)],[(12,2),(12,22)]],
    'fib': [[(2,3),(21,3)],[(2,8),(21,8)],[(2,13),(21,13)],[(2,18),(21,18)],[(2,22),(14,22)]],
    'patterns': [[(4,19),(7,5),(15,17),(21,5),(21,21),(4,19)]],
    'path': [[(3,18),(7,14),(11,17),(15,9),(21,5)]],
    'brush': [[(3,20),(7,12),(11,11),(14,14),(12,18),(3,20)],[(12,9),(16,12),(21,6)]],
    'stay': [[(3,16),(14,4),(18,8),(7,20),(3,20),(3,16)],[(16,16),(16,13),(20,13),(20,16)],[(14,16),(22,16),(22,23),(14,23),(14,16)]],
    'long': [[(4,3),(22,3)],[(4,21),(22,21)],[(8,8),(8,16),(13,16)]],
    'short': [[(4,3),(22,3)],[(4,21),(22,21)],[(17,8),(12,8),(11,11),(16,13),(16,16),(11,17)]],
    'rectangle': [[(5,5),(19,5),(19,19),(5,19),(5,5)]],
    'up': [[(12,3),(21,13),(15,13),(15,22),(9,22),(9,13),(3,13),(12,3)]],
    'down': [[(12,22),(21,12),(15,12),(15,3),(9,3),(9,12),(3,12),(12,22)]],
    'arrow': [[(3,21),(10,10),(12,12),(21,3),(18,12),(16,11),(7,19),(3,21)]],
    'channel': [[(3,18),(18,3)],[(7,22),(22,7)]],
    'pitchfork': [[(2,21),(8,15),(12,19),(21,10)],[(8,15),(4,11),(13,2)],[(8,15),(18,5)]],
    'fibChannel': [[(3,20),(17,6)],[(6,22),(20,8)],[(10,22),(21,11)]],
    'fibFan': [[(3,21),(21,4)],[(3,21),(21,10)],[(3,21),(21,16)]],
    'gannFan': [[(3,21),(21,21)],[(3,21),(21,15)],[(3,21),(21,9)],[(3,21),(15,3)],[(3,21),(7,3)]],
    'gannBox': [[(4,4),(20,4),(20,20),(4,20),(4,4)],[(4,12),(20,12)],[(12,4),(12,20)],[(4,20),(20,4)]],
    'text': [[(5,4),(19,4)],[(12,4),(12,21)],[(8,21),(16,21)]],
    'priceNote': [[(3,19),(10,11)],[(10,5),(22,5),(22,14),(10,14),(10,5)],[(13,8),(19,8)],[(13,11),(18,11)]],
    'ruler': [[(3,17),(17,3),(21,7),(7,21),(3,17)],[(13,7),(15,9)],[(10,10),(12,12)],[(7,13),(9,15)]],
    'dateRange': [[(4,5),(4,19)],[(20,5),(20,19)],[(4,12),(20,12)],[(7,9),(4,12),(7,15)],[(17,9),(20,12),(17,15)]],
    'datePriceRange': [[(4,5),(20,5),(20,19),(4,19),(4,5)],[(4,19),(20,5)],[(15,5),(20,5),(20,10)]],
    'zoom': [[(15,15),(22,22)],[(10,6),(10,14)],[(6,10),(14,10)]],
    'zoomOut': [[(15,15),(22,22)],[(6,10),(14,10)]],
    'magnet': [[(5,3),(5,13),(6,17),(9,20),(15,20),(18,17),(19,13),(19,3),(14,3),(14,13),(13,15),(11,15),(10,13),(10,3),(5,3)],[(5,8),(10,8)],[(14,8),(19,8)]],
    'lock': [[(8,10),(8,7),(9,4),(12,3),(15,4),(16,7),(16,10)]],
    'eye': [[(2,12),(5,7),(9,5),(15,5),(19,7),(22,12),(19,17),(15,19),(9,19),(5,17),(2,12)]],
    'trash': [[(4,6),(20,6)],[(9,6),(9,3),(15,3),(15,6)],[(7,6),(8,22),(16,22),(17,6)]],
    # Existing TradingView SVG paths, on the same 24-unit grid.
    'chevron-left': [[(15,5),(8,12),(15,19)]],
    'chevron-right': [[(9,5),(16,12),(9,19)]],
    'chevron-down': [[(5,9),(12,16),(19,9)]],
    'close': [[(6,6),(18,18)],[(18,6),(6,18)]],
    'plus': [[(12,5),(12,19)],[(5,12),(19,12)]],
    'minus': [[(5,12),(19,12)]],
    'play': [[(7,4),(19,12),(7,20),(7,4)]],
    'pause': [[(8,4),(8,20)],[(16,4),(16,20)]],
    'step-forward': [[(5,4),(16,12),(5,20),(5,4)],[(19,4),(19,20)]],
    'step-back': [[(19,4),(8,12),(19,20),(19,4)],[(5,4),(5,20)]],
    'star': [[(12,2),(15,8),(22,9),(17,14),(18,22),(12,18),(6,22),(7,14),(2,9),(9,8),(12,2)]],
}
DRAG_HANDLE_DOTS = [(x, y) for x in (3, 8) for y in (4, 9, 14)]

CIRCLES = {
    'cursor-dot': [(12,12,2)], 'cursor-highlight': [(12,12,8),(12,12,2)],
    'search': [(10,10,7)], 'settings': [(12,12,3)],
    'compare': [(12,12,9.5)], 'alert': [(10,11.5,7.5)], 'camera': [(12,12.5,3.5)],
    'trend': [(5,19,1.7),(19,5,1.7)], 'ray': [(4,12,1.8)],
    'fib': [(21,8,1.5),(2,13,1.5),(2,21,1.5)],
    'patterns': [(4,19,1.5),(7,5,1.5),(15,17,1.5),(21,5,1.5),(21,21,1.5)],
    'path': [(3,18,1.5),(7,14,1.5),(11,17,1.5),(15,9,1.5),(21,5,1.5)],
    'long': [(4,3,1.7),(4,21,1.7)], 'short': [(4,3,1.7),(4,21,1.7)],
    'rectangle': [(5,5,1.3),(19,5,1.3),(5,19,1.3),(19,19,1.3)],
    'channel': [(3,18,1.5),(18,3,1.5),(7,22,1.5),(22,7,1.5)],
    'zoom': [(10,10,7)], 'zoomOut': [(10,10,7)],
    'more': [(5,12,1),(12,12,1),(19,12,1)],
    'eye': [(12,12,3)], 'smile': [(12,12,9),(8,9,.6),(16,9,.6)],
}


def icon(master, name, size, color='#B8BBC2', *, filled=False):
    if name in ('schiffPitchfork','modifiedSchiffPitchfork'):
        name = 'pitchfork'
    if name == 'fibExtension':
        name = 'fib'
    elif name in ('xabcd','abcd','headShoulders'):
        name = 'patterns'
    factor = size * 4 / 24
    image = Image.new('RGBA', (size*4, size*4))
    draw = ImageDraw.Draw(image)
    if name in ('fibTimeZone', 'fibTrendTime'):
        name = 'fib'
    stroke = max(1, round(1.2*factor))
    if name == 'regressionTrend':
        name = 'channel'
    if name in ('activeBadge','badge'):
        box = tuple(round(v*factor) for v in (1,1,23,23))
        draw.ellipse(box,fill='#ECECEC' if name=='activeBadge' else None,outline='#83858A',width=stroke)
    if name == 'star' and filled:
        draw.polygon([(round(x*factor),round(y*factor)) for x,y in LINES['star'][0]],
                     fill=color)
    for points in LINES.get(name, []):
        draw.line([(round(x*factor),round(y*factor)) for x,y in points],
                  fill=color, width=stroke, joint='curve')
    for x,y,r in CIRCLES.get(name, []):
        box = tuple(round(v*factor) for v in (x-r,y-r,x+r,y+r))
        draw.ellipse(box, fill=None, outline=color, width=stroke)
    if name == 'drag-handle':
        for x, y in DRAG_HANDLE_DOTS:
            box = tuple(round(v * factor) for v in (x + 5.5 - 1, y + 3 - 1, x + 5.5 + 1, y + 3 + 1))
            draw.ellipse(box, fill=color)
    if name == 'lock':
        draw.rounded_rectangle(tuple(round(v*factor) for v in (5,10,19,22)),
                               radius=round(2*factor), outline=color, width=stroke)
    if name == 'smile':
        draw.arc(tuple(round(v*factor) for v in (7,9,17,17)), 10, 170, fill=color, width=stroke)
    if isinstance(name,tuple):
        rows,columns=name
        draw.rounded_rectangle(tuple(round(v*factor) for v in (3,4,21,20)),radius=round(1.5*factor),
                               outline=color,width=stroke)
        for col in range(1,columns):
            x=round((3+18*col/columns)*factor)
            draw.line((x,round(4*factor),x,round(20*factor)),fill=color,width=stroke)
        for row in range(1,rows):
            y=round((4+16*row/rows)*factor)
            draw.line((round(3*factor),y,round(21*factor),y),fill=color,width=stroke)
    return ImageTk.PhotoImage(image.resize((size,size),Image.Resampling.LANCZOS), master=master)



def control_icon(widget, name, size, color='#B8BBC2', *, filled=False):
    """Cache DPI-scaled control images for the lifetime of their window."""
    window = widget.winfo_toplevel()
    pixels = max(1, round(size * widget.winfo_fpixels('1i') / 96))
    cache = getattr(window, '_workspace_control_icons', None)
    if cache is None:
        cache = window._workspace_control_icons = {}
    key = (name, pixels, color, filled)
    if key not in cache:
        cache[key] = icon(window, name, pixels, color, filled=filled)
    return cache[key]
