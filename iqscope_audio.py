"""Explicit bounded receiver-audio import. Audio is never represented as RF IQ."""
import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
from scipy import signal
from scipy.io import wavfile
from iqscope_tones import scan_tones
from iqscope_cw import search_cw
from iqscope_rtty import decode_rtty
from iqscope_afsk import decode_afsk1200
from iqscope_ao40 import search_ao40_audio, write_ao40_artifacts
from iqscope_psk_audio import search_audio_psk
from iqscope_psk import write_psk_artifacts
from iqscope_ax25 import decode_psk_ax25, write_psk_ax25_artifacts
from iqscope_pocsag_audio import decode_pocsag_audio
from iqscope_pocsag import write_pocsag_artifact


def decode_audio(path,seconds=20):
    path = Path(path)
    if path.suffix.lower() not in ('.mp3','.wav'):
        raise ValueError('Receiver audio must be MP3 or WAV')
    if not 1<=seconds<=20:
        raise ValueError('Audio duration must be 1 to 20 seconds')
    if not shutil.which('ffmpeg'):
        raise ValueError('Audio import requires ffmpeg installed on PATH')
    process = subprocess.run(['ffmpeg','-nostdin','-v','quiet','-protocol_whitelist','file,pipe',
                              '-f','mp3' if path.suffix.lower()=='.mp3' else 'wav','-i',str(path),
                              '-t',str(seconds),'-ac','1','-ar','8000',
                              '-f','f32le','pipe:1'],capture_output=True,timeout=20)
    if process.returncode or not process.stdout:
        raise ValueError('ffmpeg could not decode this audio input')
    if len(process.stdout)>seconds*8000*4:
        raise ValueError('Decoded audio exceeded duration budget')
    audio = np.frombuffer(process.stdout,dtype='<f4')
    if len(audio)<1600 or not np.all(np.isfinite(audio)):
        raise ValueError('Need at least 0.2 seconds of finite decoded audio')
    return audio,8000


def analyze_audio(path,out,seconds=20):
    audio,fs = decode_audio(path,seconds)
    out = Path(out)
    out.mkdir(parents=True,exist_ok=True)
    analytic = signal.hilbert(audio)
    ao40=search_ao40_audio(audio,fs)
    write_ao40_artifacts(ao40,out)
    psk = search_audio_psk(audio,fs)
    psk_ax25 = decode_psk_ax25(psk['candidates'])
    write_psk_artifacts(psk,out)
    write_psk_ax25_artifacts(psk_ax25,out)
    cw = search_cw(analytic,fs)
    afsk = decode_afsk1200(audio,fs)
    rtty = decode_rtty(analytic,fs)
    pocsag = decode_pocsag_audio(audio,fs)
    write_pocsag_artifact(pocsag,out)
    rtty['frequency_reference'] = 'audio_hz'
    for candidate in rtty['candidates']:
        p = candidate['parameters']
        candidate['channel'] = {'audio_frequency_hz':(p['low_tone_hz']+p['high_tone_hz'])/2}
    for candidate in cw['candidates']:
        candidate['channel'] = {'audio_frequency_hz':candidate['channel']['frequency_hz']}
    for channel in cw.get('channels_examined',[]):
        channel['audio_frequency_hz'] = channel.pop('frequency_hz')
        channel.pop('offset_hz',None)
    frequency,power = signal.welch(audio,fs,nperseg=min(1024,len(audio)))
    power_db = 10*np.log10(np.maximum(power,1e-30))
    size = 512
    starts = np.unique(np.linspace(0,len(audio)-size,min(96,len(audio)//size),dtype=int))
    window = np.hanning(size)
    rows = np.array([audio[start:start+size]*window for start in starts])
    waterfall = 10*np.log10(np.maximum(abs(np.fft.rfft(rows,axis=1))**2/(fs*np.sum(window**2)),1e-30))
    wavfile.write(out/'audio-preview.wav',fs,(np.clip(audio,-1,1)*32767).astype(np.int16))
    report = {'schema_version':'0.3','source':str(path),'source_kind':'receiver_audio',
              'sample_rate':fs,'center_frequency_hz':None,'frequency_reference':'audio_hz',
              'analyzed_seconds':len(audio)/fs,'requested_seconds':seconds,
              'duration_scope':'At most the requested first audio seconds; source duration is not measured.',
              'tone_scan':scan_tones(audio), 'audio_artifact':'audio-preview.wav','signals':[],'wideband_trials':[cw,rtty,afsk,psk,psk_ax25,ao40,pocsag],
              'spectrum':{'frequency_hz':frequency.tolist(),'power_db':power_db.tolist()},
              'waterfall':{'power_db':waterfall.tolist(),'time_seconds':(starts/fs).tolist(),'sampled_windows':True},
              'capabilities':[{'id':'audio_tones','family':'DTMF / ZVEI-1 / CCIR / CTCSS','validation':'Tone and timing candidates only, no checksum'},
                              {'id':'pocsag','family':'POCSAG receiver audio','validation':'Exact batch sync, BCH(31,21) plus even parity; at most two corrected bits per complete message; no CRC'},
                              {'id':'ao40_fec','family':'AO-40 FEC / DBPSK','validation':'Viterbi and two Reed-Solomon parity checks; no CRC'},
                              {'id':'psk_generic','family':'BPSK / QPSK receiver audio','validation':'phase/timing candidates; BPSK G3RUH AX.25 UI has separate CRC-16/X-25 checks'},
                              {'id':'cw_morse','family':'CW / Morse','validation':'timing candidates only; no checksum'},
                              {'id':'rtty_ita2','family':'RTTY / ITA2','validation':'framing candidates only; no checksum'},
                              {'id':'afsk1200_ax25','family':'AFSK1200 / AX.25 UI','validation':'CRC-16/X-25 and UI structure, not sender identity'}],
              'limitations':['Receiver audio, not original RF IQ; no RF center, phase or original bandwidth can be recovered.',
                             'PSK trials use derived analytic audio with 2x interpolation, not original RF IQ; G3RUH/AX.25 UI is separately CRC-checked.',
                             'Mono mixdown at 8 kHz; stereo cancellation and lossy compression may affect results.',
                             'CW/RTTY/PSK candidates, AFSK1200/BPSK G3RUH AX.25 UI, POCSAG levels and standard AO-40 FEC; no voice transcription or military protocol decoding.',
                             'First 1–20 seconds only; CW/RTTY text is candidate content; AX.25 FCS does not establish sender identity.',
                             'RTTY tests at most the first 12 seconds; PSK tests at most four three-second windows.']}
    if cw['candidates']:
        cw['candidates'][0]['text_artifact'] = 'cw-candidate.txt'
        (out/'cw-candidate.txt').write_text(cw['candidates'][0]['text'],encoding='utf-8')
    if rtty['candidates']:
        rtty['candidates'][0]['text_artifact'] = 'rtty-candidate.txt'
        (out/'rtty-candidate.txt').write_text(rtty['candidates'][0]['text'],encoding='utf-8')
    if afsk['frames']:
        report['frame_artifact'] = 'ax25-frames.json'
        (out/'ax25-frames.json').write_text(json.dumps(afsk,indent=2))
    (out/'report.json').write_text(json.dumps(report,indent=2))
    return report
