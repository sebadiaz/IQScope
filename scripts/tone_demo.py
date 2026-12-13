"""Generate reproducible synthetic receiver audio and corresponding FM baseband."""
import argparse
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly


def demo():
    def tone(freq, ms):
        return np.sin(2*np.pi*freq*np.arange(ms*8)/8000)

    pause = np.zeros(1600)
    keys = [tone(a,100)+tone(b,100) for a,b in [(770,1336),(697,1336),(941,1477)]]
    zvei = [tone(f,70) for f in [1060,2600,1160,1270,2400]]
    ccir = [tone(f,100) for f in [1124,1197,1275,1358,1446]]
    audio = .4*np.concatenate([pause,keys[0],pause,keys[1],pause,keys[2],pause,
                               *zvei,pause,*ccir,pause,tone(88.5,1200),pause])
    # Include receiver noise and an off-center carrier for automatic discovery.
    rng = np.random.default_rng(42)
    audio += rng.normal(0,.01,len(audio))
    inst_freq = 9000 + 4200*resample_poly(audio,6,1)
    iq = np.exp(2j*np.pi*np.cumsum(inst_freq)/48000)
    iq += .02*(rng.normal(size=len(iq))+1j*rng.normal(size=len(iq)))
    return audio, iq


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    directory = parser.parse_args().directory
    directory.mkdir(exist_ok=True,parents=True)
    audio, iq = demo()
    wavfile.write(directory/'tones.wav',8000,(audio*32767).astype('<i2'))
    iq.astype('<c8').tofile(directory/'tones-fm-48000.cf32')
