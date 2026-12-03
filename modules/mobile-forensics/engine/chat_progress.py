"""Conservative visual observations; never certify conversation completeness."""
import math
import numpy as np
from PIL import Image, ImageChops


def chat_changed(before, after, options):
    if before.size != after.size:
        return False
    region = (0, int(before.height * options.get('regionTop', .15)), before.width,
              int(before.height * options.get('regionBottom', .85)))
    a, b = before.crop(region).convert('L'), after.crop(region).convert('L')
    a.thumbnail((480, 1000)); b = b.resize(a.size)
    histogram = ImageChops.difference(a, b).histogram()
    return sum(histogram[18:]) / (a.width * a.height) > .003


def observe_scroll(before, after, options):
    """Look for overlapping content translated vertically inside the chat region.

    Fixed toolbars, a changing clock or a lone animation are not proof of scrolling.
    Return an observation, not an endpoint or proof of a successful input command.
    """
    if before.size != after.size:
        return 'geometry-changed'
    if not chat_changed(before, after, options):
        return 'stationary'
    region = (int(before.width * .05), int(before.height * options.get('regionTop', .15)),
              int(before.width * .95), int(before.height * options.get('regionBottom', .85)))
    original_a, original_b = before.crop(region).convert('L'), after.crop(region).convert('L')
    step=max(1,math.ceil(max(original_a.width/180,original_a.height/360)))
    size=(max(1,original_a.width//step),max(1,original_a.height//step))
    a=original_a.resize(size,Image.Resampling.BILINEAR)
    b=original_b.resize(size,Image.Resampling.BILINEAR)
    a, b = np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)
    if min(a.shape) < 20:
        return 'changed'
    def edges(frame):
        return (np.abs(np.diff(frame, axis=1, prepend=frame[:, :1])) > 14) | (np.abs(np.diff(frame, axis=0, prepend=frame[:1])) > 14)
    ea, eb = edges(a), edges(b)
    def score(x, y, ex, ey):
        mask = ex | ey
        # Require distributed structure; blank backgrounds cannot match themselves.
        if mask.sum() < 150 or np.count_nonzero(mask.sum(axis=1) >= 3) < min(20, len(x) * .25):
            return 1.
        return float(np.minimum(np.abs(x-y)[mask], 64).mean() / 64)
    baseline = score(a, b, ea, eb)
    candidates=[]
    for shift in range(3, int(len(a) * .7)):
        for signed in (shift, -shift):
            x, y = (a[:-shift], b[shift:]) if signed > 0 else (a[shift:], b[:-shift])
            ex, ey = (ea[:-shift], eb[shift:]) if signed > 0 else (ea[shift:], eb[:-shift])
            candidate = score(x, y, ex, ey)
            candidates.append((candidate,signed))
    # Resizing before alignment puts thin text strokes on different sampling
    # phases. An actual 528 px scroll need not be an integer at preview scale.
    # Refine several distinct peaks in original pixels, then resize the ALIGNED
    # overlap together. Considering multiple peaks also rejects a misleading
    # periodic row/bubble match in the coarse search.
    peaks=[]
    for candidate in sorted(candidates):
        if all(abs(candidate[1]-p)>4 for p in peaks): peaks.append(candidate[1])
        if len(peaks)==8: break
    scale=original_a.height/len(a)
    shifts=set()
    for peak in peaks:
        center=round(peak*scale)
        shifts.update(range(center-math.ceil(scale),center+math.ceil(scale)+1))
    def aligned_score(signed):
        shift=abs(signed)
        if not 3*scale<=shift<original_a.height*.7: return 1.
        top_a,top_b=(0,shift) if signed>0 else (shift,0)
        height=original_a.height-shift
        aligned_width=min(360,original_a.width)
        aligned_size=(aligned_width,max(1,round(height*aligned_width/original_a.width)))
        x,y=(np.asarray(p.resize(aligned_size,Image.Resampling.BILINEAR,box=(0,top,p.width,top+height)),dtype=np.float32)
             for p,top in ((original_a,top_a),(original_b,top_b)))
        return score(x,y,edges(x),edges(y))
    refined=[(aligned_score(signed),signed) for signed in shifts]
    # Layout and capture scaling can also produce fractional source-pixel shifts.
    # Refine each independent peak without relaxing the match/uniqueness checks.
    centers=[]
    for value,signed in sorted(refined):
        if all(abs(signed-c)>4*scale for c in centers): centers.append(signed)
        if len(centers)==8: break
    for center in centers:
        for fraction in (-.75,-.5,-.25,.25,.5,.75):
            signed=center+fraction
            refined.append((aligned_score(signed),signed))
    best=min(refined,default=(1.,0))
    # Repetitive bubble layouts may align in several places. Prefer uncertainty.
    alternative=min((value for value,shift in refined if abs(shift-best[1])>4*scale),default=1.)
    if best[0]>.04 and alternative-best[0]<.025:
        return 'changed'
    if best[0] < .22 and best[0] < baseline * .5:
        expected = 1 if options.get('direction', 'down') == 'down' else -1
        return 'moved' if best[1] * expected > 0 else 'opposite'
    return 'changed'
