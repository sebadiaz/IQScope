"""Bounded tone evidence on mono audio at 8 kHz. Times are local to the audio."""
import numpy as np
from scipy import fft

KEYS = ('123A', '456B', '789C', '*0#D')
ROWS = np.array([697, 770, 852, 941])
COLS = np.array([1209, 1336, 1477, 1633])
# Digits 0..9 followed by repeat (E). Other special functions are unsupported.
PLANS = {
    'ZVEI-1': (70, np.array([2400,1060,1160,1270,1400,1530,1670,1830,2000,2200,2600])),
    'CCIR': (100, np.array([1981,1124,1197,1275,1358,1446,1540,1640,1747,1860,2110])),
}
CTCSS = np.array([67,69.3,71.9,74.4,77,79.7,82.5,85.4,88.5,91.5,94.8,97.4,100,
    103.5,107.2,110.9,114.8,118.8,123,127.3,131.8,136.5,141.3,146.2,151.4,156.7,
    159.8,162.2,165.5,167.9,171.3,173.8,177.3,179.9,183.5,186.2,189.9,192.8,
    196.6,199.5,203.5,206.5,210.7,218.1,225.7,229.1,233.6,241.8,250.3,254.1])


def _spectra(x, size, hop, nfft):
    frames = np.lib.stride_tricks.sliding_window_view(x, size)[::hop]
    window = np.hanning(size)
    weighted = (frames - frames.mean(axis=1, keepdims=True))*window
    # Normalize a sinusoid's peak power by total window-weighted mean square.
    total = np.sum(weighted**2, axis=1)/np.sum(window**2)
    power = abs(fft.rfft(weighted, nfft))**2 * (2/window.sum()**2)
    return power / np.maximum(total[:, None], 1e-18)


def _peak(power, nfft, low, high):
    first = int(low*nfft/8000)
    k = first + power[:, first:int(high*nfft/8000)].argmax(axis=1)
    i = np.arange(len(k))
    left, top, right = power[i,k-1], power[i,k], power[i,k+1]
    shift = np.clip((right-left)/np.maximum(2*(2*top-left-right),1e-15), -.5, .5)
    return (k+shift)*8000/nfft, top


def _runs(labels):
    edges = np.r_[0, np.flatnonzero(np.diff(labels))+1, len(labels)]
    for start, end in zip(edges, edges[1:]):
        if labels[start] >= 0:
            yield int(start), int(end), int(labels[start])


def _event(system, value, start, end, frequencies):
    return dict(system=system, value=value, start_s=round(start,3), end_s=round(end,3),
                measured_hz=[round(float(f),2) for f in frequencies])


def _short_tones(x):
    # 30 ms windows every 10 ms. Center each estimate in its 10 ms interval.
    power = _spectra(np.pad(x,80),240,80,1024)
    low, a = _peak(power,1024,640,1010)
    high, b = _peak(power,1024,1140,1720)
    r = abs(low[:,None]-ROWS).argmin(axis=1)
    c = abs(high[:,None]-COLS).argmin(axis=1)
    valid = ((abs(low-ROWS[r]) <= .015*ROWS[r]) & (abs(high-COLS[c]) <= .015*COLS[c])
             & (a+b > .80) & (a > .16*b) & (b > .16*a))
    for i,j,key in _runs(np.where(valid,4*r+c,-1)):
        if j-i >= 3:
            yield _event('DTMF',KEYS[key//4][key%4],i/100,j/100,
                         [np.median(low[i:j]),np.median(high[i:j])])

    freq, strength = _peak(power,1024,1000,2700)
    for system,(duration,plan) in PLANS.items():
        nearest = abs(freq[:,None]-plan).argmin(axis=1)
        valid = (strength > .80) & (abs(freq-plan[nearest]) <= .015*plan[nearest])
        group = []
        for i,j,k in _runs(np.where(valid,nearest,-1)):
            if group and i-group[-1][1] > 2:
                group = []
            if not duration-20 <= (j-i)*10 <= duration+10 or (k==10 and not group):
                group = []
                continue
            group.append((i,j,k))
            if len(group)==5:
                digits = ''
                for _,_,symbol in group:
                    digits += digits[-1] if symbol==10 else str(symbol)
                yield _event(system,digits,group[0][0]/100,j/100,
                             [np.median(freq[s:e]) for s,e,_ in group])
                group = []


def _subtones(x):
    power = _spectra(x,4800,800,8192)
    freq, strength = _peak(power,8192,60,265)
    nearest = abs(freq[:,None]-CTCSS).argmin(axis=1)
    valid = (strength > .025) & (abs(freq-CTCSS[nearest]) <= .65)
    for i,j,k in _runs(np.where(valid,nearest,-1)):
        if j-i >= 3:
            # Refine the edges with 100 ms coherent measurements. A partial
            # 600 ms window can otherwise predate the tone by half a second.
            blocks = x[i*800:(j+5)*800].reshape(-1,800)
            ref = np.exp(-2j*np.pi*CTCSS[k]*np.arange(800)/8000)
            amplitude = abs(np.mean((blocks-blocks.mean(axis=1,keepdims=True))*ref,axis=1))
            active = np.flatnonzero(amplitude >= .3*np.median(amplitude[2:-2]))
            if len(active) >= 7:
                start, end = i+int(active[0]), i+int(active[-1])+1
                yield _event('CTCSS',f'{CTCSS[k]:.1f}',start/10,end/10,[np.median(freq[i:j])])


def scan_tones(audio):
    """First 20 seconds of 8 kHz audio, up to 128 chronological candidates."""
    x = np.asarray(audio[:160000],dtype=float)
    events = list(_short_tones(x)) if len(x)>=320 else []
    if len(x)>=6400:
        events.extend(_subtones(x))
    events.sort(key=lambda e:e['start_s'])
    return dict(status='unvalidated_candidates', analyzed_seconds=len(x)/8000,
                duration_limited=len(audio)>len(x), omitted=len(events[128:]), events=events[:128])
