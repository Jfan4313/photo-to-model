"""Find repeatable height breaks and long, open-sided roof candidates.

All coordinates originate in the current flight. Only height evidence is used
to propose a lower roof. Its underside and concealed wall remain unverified.
"""
import cv2 as cv
import numpy as np
from scipy.ndimage import median_filter, uniform_filter, maximum_filter


def axes(points):
    """Estimate the dominant pair of perpendicular building directions."""
    from survey import grid, fill
    low, high = np.percentile(points[:, :2], [.05, 99.95], axis=0)
    step = max(.5, (high-low).max()/1400)
    cells = np.floor((points[:, :2]-low)/step).astype('i')
    w, h = np.ceil((high-low)/step).astype('i')
    inside = ((cells >= 0) & (cells < [w, h])).all(1)
    height = grid(*cells[inside].T, points[inside, 2], w, h, .65)
    z = fill(height)
    image = np.uint8(np.clip((z-np.percentile(z, 5))*10, 0, 255))
    edge = cv.Canny(image, 40, 85)
    edge[cv.dilate(np.isfinite(height).astype('u1'), np.ones((3, 3), 'u1')) == 0] = 0
    lines = cv.HoughLinesP(edge, 1, np.pi/720, 65, minLineLength=48, maxLineGap=8)
    if lines is None:
        return np.eye(3)
    delta = lines[:, 0, 2:] - lines[:, 0, :2]
    weights = np.linalg.norm(delta, axis=1)
    angles = np.arctan2(delta[:, 1], delta[:, 0])
    # Prefer the strongest rectilinear group over an average of unrelated streets.
    folded = np.angle(np.exp(4j*angles))/4
    bins = np.arange(-45, 45, .5)
    direction = np.deg2rad(bins)
    distance = np.abs(np.angle(np.exp(4j*(folded[:,None] - direction[None,:]))))/4
    score = (distance < np.deg2rad(1.5)).T @ weights**2
    keep = distance[:,np.argmax(score)] < np.deg2rad(1.5)
    if weights[keep].sum()*step < 80 or score.max() < .25*(weights**2).sum():
        return np.eye(3)
    angle = np.angle(np.average(np.exp(4j*angles[keep]), weights=weights[keep]**2))/4
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])


def bridge_roofs(z, raw, valid, step):
    """Extend a roof across a missing strip only with support on both sides."""
    observed = np.isfinite(raw)
    rows = np.arange(z.shape[1])[None, :]
    left = np.maximum.accumulate(np.where(observed, rows, -10000), axis=1)
    right = np.minimum.accumulate(np.where(observed, rows, 10000)[:, ::-1], axis=1)[:, ::-1]
    width = right-left
    near = ~observed & (width*step <= 12) & (left >= 0) & (right < z.shape[1])
    y, x = np.where(near)
    l, r = left[y, x], right[y, x]
    a, b = raw[y, l], raw[y, r]
    same = (np.abs(a-b) <= .42+.08*step*(r-l))
    # Require local coherence on both sides and a rise above the surrounding grade.
    base = np.nanpercentile(raw, 10)
    same &= (np.minimum(a, b) > base+3)
    support = uniform_filter(observed.astype('f4'), (9, 5))
    same &= (support[y, l] > .28) & (support[y, r] > .28)
    y, x, l, r, a, b = (v[same] for v in (y, x, l, r, a, b))
    count = int((~valid[y, x]).sum())
    z[y, x] = a+(b-a)*(x-l)/(r-l)
    valid[y, x] = True
    return count


def lower_roof(z, raw, step):
    """Locate two long, parallel drops enclosing a coherent lower roof."""
    profile = median_filter(z, (1, 9))
    drop = profile[:-1]-profile[1:]
    edge = (drop > 2.2) & np.isfinite(raw[:-1]) & np.isfinite(raw[1:])
    votes = edge.sum(axis=1)
    peaks = np.where((votes >= max(20, 14/step)) & (votes == maximum_filter(votes, 5)))[0]
    best = None
    for a in peaks[(peaks >= 3) & (peaks < len(z)-3)]:
        for b in peaks[(peaks > a+3/step) & (peaks < np.minimum(a+36/step, len(z)-3))]:
            width = (b-a)*step
            back = edge[max(0, a-2):a+3].any(0)
            front = edge[max(0, b-2):b+3].any(0)
            support = back & front
            if support.sum()*step < max(18, width*1.5):
                continue
            level = np.median(profile[a+3:b-2], axis=0)
            inside = (profile[a-3] > level+1.8) & (profile[b+3] < level-2.5)
            inside &= np.abs(profile[b-2]-profile[a+3]) < .16*width+.65
            inside &= np.isfinite(raw[a+1:b+1]).mean(0) > .55
            joined = cv.morphologyEx(inside.astype('u1')[None, :], cv.MORPH_CLOSE, np.ones((1, 9), 'u1'))[0]
            runs = np.diff(np.r_[0, joined, 0].astype('i'))
            starts, stops = np.flatnonzero(runs == 1), np.flatnonzero(runs == -1)
            for left, right in zip(starts, stops):
                if (right-left)*step < max(24, width*3):
                    continue
                section = slice(left, right)
                if support[section].mean() < .32 or inside[section].mean() < .85:
                    continue
                score = support[section].sum()
                if best is None or score > best[0]:
                    best = (score, left, right, a, b)
    return best

def vertical_breaks(z, valid):
    # Keep changes of level only when both sides persist along the edge.
    complete = valid[:-1,:-1] & valid[:-1,1:] & valid[1:,:-1] & valid[1:,1:]
    masks = []
    for axis in [0, 1]:
        jump = np.diff(z, axis=axis)
        first = np.take(jump, np.arange(jump.shape[1-axis]-1), axis=1-axis)
        second = np.take(jump, np.arange(1,jump.shape[1-axis]), axis=1-axis)
        stable = (abs(first)>1.8) & (first*second>3.24) & (abs(first-second)<.85)
        stable &= complete
        stable &= uniform_filter(stable.astype('f4'),(1,9) if axis==0 else (9,1))>.67
        masks.append(stable)
    return masks

def reject_spikes(z, step):
    """Reject isolated high and low returns, keeping supported edges and ridges."""
    window = max(3, 2*int(2/step)+1)
    ref = median_filter(z, window)
    bad = abs(z-ref) > max(3., 6*step)
    count, labels, stats, _ = cv.connectedComponentsWithStats(bad.astype('u1'), 8)
    small = stats[:,cv.CC_STAT_AREA]*step**2 <= 6
    small[0] = False
    # Adjacent samples of the same height outside the candidate indicate
    # a real roof corner or ridge that extends beyond the median window.
    for axis in (0,1):
        for direction in (-1,1):
            neighbor = np.roll(z,direction,axis)
            border = bad & ~np.roll(bad,direction,axis)
            border &= abs(neighbor-z)<.65
            small[labels[border]]=False
    invalid = small[labels]
    z[invalid] = ref[invalid]
    return int(invalid.sum())


def regularize_roofs(z, raw, valid, step, excluded=None):
    """Fit local slopes on supported roof interiors without rounding step edges."""
    observed = np.isfinite(raw)
    from scipy import ndimage as ndi
    if not observed.any():
        return 0
    # Estimate the local surface from a robust neighborhood median, then check departures
    # from the local tangent. Long edges and broad changes of slope stay in place.
    radius = max(2, round(2 / step))
    width = 2 * radius + 1
    ref = median_filter(z, 5)
    count = uniform_filter(observed.astype('f4'), width)
    smooth = ndi.gaussian_filter(ref, max(1., 1.2/step))
    height = z - np.nanpercentile(raw, 10)
    stable = valid & (height > 3.) & (count > .34)
    if excluded is not None:
        stable &= ~excluded
    # Exclude any neighborhood crossing a discontinuity or a narrow object.
    jump = np.zeros(z.shape, bool)
    for axis in (0, 1):
        difference = np.abs(np.diff(ref, axis=axis)) > .55
        lo, hi = [slice(None)]*2, [slice(None)]*2
        lo[axis], hi[axis] = slice(None,-1), slice(1,None)
        jump[tuple(lo)] |= difference
        jump[tuple(hi)] |= difference
    stable &= ~maximum_filter(jump, 5)
    # Reject roofs with excessive residual variation or insufficient support.
    residual = np.abs(ref-smooth)
    stable &= uniform_filter(residual, width) < .13
    stable &= np.abs(smooth-z) < .6
    # Correct the local trend only with samples compatible with the estimated surface.
    m = observed & (np.abs(raw-smooth)<.32)
    weight = ndi.gaussian_filter(m.astype('f4'), 1.5/step)
    diff = ndi.gaussian_filter(np.where(m,raw-smooth,0.), 1.5/step)
    estimate = smooth + diff/np.maximum(weight, .15)
    stable &= weight > .28
    # Taper the correction at the perimeter of each supported patch.
    taper = np.clip(ndi.distance_transform_edt(stable)/3., 0, 1)
    z[stable] += (np.clip(estimate-z,-.48,.48)*taper)[stable]
    return int(stable.sum())
