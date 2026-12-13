"""Small, explicit decoder registry. Analog trials are never protocol validation."""
from dataclasses import dataclass, asdict
from fractions import Fraction
from pathlib import Path
import math

import numpy as np
from scipy import signal
from scipy.io import wavfile
from iqscope_tones import scan_tones
from iqscope_adsb import mode_s_remainder, enrich_adsb_frames


@dataclass(frozen=True)
class Capability:
    id: str
    family: str
    scope: str
    validation: str


CAPABILITIES = (
    Capability('audio_tones','DTMF / ZVEI-1 / CCIR / CTCSS','first 20 seconds of FM and AM candidates or receiver audio','frequency and duration candidates only, no checksum or identity'),
    Capability('rs41_gfsk','RS41 / GFSK','4800-baud GFSK, 320/518-byte frames; declared sonde ID/counter, legacy GNSS position and velocity, raw measurements; four channels, ten seconds','every complete block payload CRC-16 and strict layout; sync/headers/RS parity excluded from CRC, no Reed-Solomon correction, calibrated PTU, UTC conversion or authentication'),
    Capability('sitor_b','SITOR-B / CCIR 476 / NAVTEX','automatic nominal 100-baud/170-Hz FSK, 4-of-7 words and five-symbol delayed copies; partial/complete NAVTEX framing and raw copy/text exports; four channels, forty seconds','constant-ratio and repeated-copy evidence only, no CRC/authentication; a single valid copy may recover an invalid one, conflicting valid copies remain erasures; no cross-window text assembly or ARQ'),
    Capability('rds_fm','FM / RDS','automatic 57-kHz biphase/DBPSK from FM IQ; declared PI, PTY/TP and partial 0A/0B PS, 2A/2B RadioText; two channels, ten seconds, 128 groups','four strict offset/CRC-10 checks per complete group and adjacent-group acquisition; no correction, authentication, cross-window state or full RDS/RDS2 application support'),
    Capability('noaa_apt','NOAA APT / FM-AM images','automatic FM/2400-Hz AM envelope and repeated dual-sync line recovery; two spectral/baseband channels, twenty seconds, forty lines per image; PNG and numeric pixels','analog A/B synchronization and nominal line timing only; no CRC, satellite identity, radiometric calibration, temperature or geolocation'),
    Capability('ais_gmsk','AIS / GMSK','9600-baud GMSK/NRZI on up to four automatic RF/spectral/baseband channels; Class A/B positions and selected static fields; other message types retained as raw payload','strict training/HDLC stuffing, CRC-16/X-25 and supported message layout; positions and identity are declarations, no authentication or vessel-state reconstruction'),
    Capability('qam16_generic','16-QAM','stationary RRC square 16-QAM; blind carrier/clock, bounded soft-bit likelihood exports, direct or four spectral channels; synthetic and PRBS15-checked conducted laboratory references','constellation/EVM and timing candidates only; arbitrary bit labels and model likelihoods, no protocol or CRC'),
    Capability('ao40_fec','AO-40 FEC / DBPSK','standard 5200-symbol frames; first six seconds of audio or direct IQ <=96 kS/s', 'distributed sync, terminated Viterbi K=7, two shortened Reed-Solomon parity checks; no CRC or authentication'),
    Capability('psk_generic', 'BPSK / QPSK / 8-PSK', 'rectangular BPSK/QPSK/8-PSK or bounded RRC BPSK/QPSK; blind carrier/phase/clock, narrowband or four spectral trials', 'phase clusters and timing only; ambiguous rotation/mapping, no protocol or CRC'),
    Capability('rtl433', 'OOK / FSK sensors', 'optional external rtl_433 on PATH; default device set, bounded automatic channel trials', 'external integrity claims only; no independent IQScope CRC'),
    Capability('lora_preamble', 'LoRa PHY (partial)', 'centered BW125/250/500kHz SF7–12 preamble/header; CR4/5–4/8 SF7–10 payload, at most 64 symbols', 'header 5-bit checksum and supported payload CRC16; no LoRaWAN interpretation or authenticity'),
    Capability('analog_ssb', 'BLU / SSB USB et LSB', 'two edge-based suppressed-carrier listening hypotheses for detected narrowband IQ; 300–3000 Hz audio; no carrier recovery', 'unvalidated audio candidates; edge-derived tuning can shift or truncate speech, no sideband or transmitter identification'),
    Capability('analog_fm', 'FM', 'mono audio candidate, 75 us de-emphasis', 'unvalidated'),
    Capability('analog_am', 'AM', 'envelope audio candidate, carrier-present AM only', 'unvalidated'),
    Capability('ofdm_cp', 'Cyclic-prefix / OFDM evidence', 'bounded periodic guard correlation; integer useful/guard lengths; no protocol classification or payload', 'heuristic structural evidence only; no CRC'),
    Capability('afsk1200_ax25', 'AFSK1200 / AX.25 UI', 'receiver audio near 1200 baud with automatic clock estimation within +/-3%, 1200/2200-Hz tones; partial APRS positions, point entities, classic T# and station-comment base91 telemetry with causal declared definitions; no RF FM frontend', 'CRC-16/X-25 and UI structure; APRS declarations, not independent content or sender verification'),
    Capability('afsk1200_fm_ax25', 'NBFM / AFSK1200 / AX.25', 'complex IQ at 20 kS/s to 2.4 MS/s; detected narrowband channels, FM discrimination and automatic AFSK clock; UI plus bounded I/S/U inspection without session reconstruction', 'CRC-16/X-25 and address/control layouts; I-mode/PID/payload candidates stay unresolved without connection state'),
    Capability('ax25_ui', 'AX.25 UI', 'HDLC/NRZI or NRZ on generic 2-FSK bits; G3RUH descrambling on BPSK; partial APRS positions, point entities, classic T# and station-comment base91 telemetry with causal declared definitions; no G3RUH-over-FSK frontend', 'CRC-16/X-25 plus UI structure; APRS declarations, not independent content or sender verification'),
    Capability('fsk4_generic', '4-FSK', 'equally spaced stationary tones; automatic baud and symbol ranks; bounded channel search', 'timing only; symbol-to-bit mapping arbitrary, no checksum'),
    Capability('fsk2_generic', '2-FSK', 'stationary channels; direct <=96 kS/s or bounded wideband search <=2.4 MS/s; blind baud and raw bits', 'timing only; protocol unknown, no checksum'),
    Capability('cw_morse', 'CW / Morse', 'A-Z and 0-9; automatic stationary carrier and 5-50 WPM timing; bounded channel search', 'timing only; no checksum'),
    Capability('rtty_ita2', 'RTTY / ITA2', '45.45/50/75/100 baud, blind tones and polarity; bounded stationary wideband channel search', 'framing only; no checksum'),
    Capability('adsb_1090es', 'Mode S / ADS-B', 'DF17/18 CRC-valid frames; callsign, TC19 velocity, TC31 v1/v2 quality/status; global airborne CPR and conservative pair NIC/Rc under recent status; TC9-18 pairs within 10s; DF17/DF18 CF0/1; >=2 MS/s', 'CRC-24'),
    Capability('pocsag', 'POCSAG paging', '512/1200/2400 baud on stationary 2-FSK candidates or demodulated receiver audio; exact batch sync, capcodes, numeric function 0 and IA5 function 3; bounded complete messages', 'BCH(31,21) plus even parity; at most two corrected bits per complete message, received words retained; no CRC or authentication; synthetic IQ and laboratory audio references'),
)


def capabilities():
    return [asdict(item) for item in CAPABILITIES]


def write_audio(audio, fs, out, name):
    if len(audio) < 100:
        return None
    audio = np.asarray(audio, dtype=np.float64)
    audio -= np.mean(audio)
    # Bound rational factors: sample rates can be non-integer after channelization.
    ratio = Fraction(48000 / fs).limit_denominator(4096)
    audio = signal.resample_poly(audio, ratio.numerator, ratio.denominator)
    peak = max(float(np.max(np.abs(audio))), 1e-12)
    wavfile.write(Path(out) / name, 48000, (audio / peak * 30000).astype(np.int16))
    return name


def analog_trials(y, rate, measurements, bandwidth, out, index):
    trials = []
    cv = measurements['envelope_variation']
    deviation = measurements['frequency_deviation_p90_hz']
    if cv < .45 and deviation > 300 and bandwidth > 5000:
        discriminator = np.angle(y[1:] * np.conj(y[:-1])) * rate / (2 * np.pi)
        audio = discriminator - np.mean(discriminator)
        audio = signal.sosfilt(signal.butter(5, min(15000, rate * .4), fs=rate, output='sos'), audio)
        alpha = math.exp(-1 / (rate * 75e-6))
        audio = signal.lfilter([1-alpha], [1, -alpha], audio)
        filename = write_audio(audio, rate, out, f'signal-{index:03d}-fm-candidate.wav')
        if filename:
            trials.append({'decoder': 'analog_fm', 'family': 'FM', 'status': 'unvalidated_candidate',
                           'audio': filename, 'evidence': [], 'parameters': {'deemphasis_us': 75}})
    # An envelope can also be OOK, fading or interference. Preserve this ambiguity.
    if .08 < cv < .85 and bandwidth > 1500:
        audio = np.abs(y).astype(np.float64)
        audio -= np.mean(audio)
        audio = signal.sosfilt(signal.butter(5, min(6000, rate * .4), fs=rate, output='sos'), audio)
        filename = write_audio(audio, rate, out, f'signal-{index:03d}-am-candidate.wav')
        if filename:
            trials.append({'decoder': 'analog_am', 'family': 'AM or envelope-modulated signal',
                           'status': 'unvalidated_candidate', 'audio': filename, 'evidence': []})
    for trial in trials:
        # Use the actual preview clock, including any resampling approximation.
        _, pcm = wavfile.read(Path(out)/trial['audio'], mmap=True)
        preview = signal.resample_poly(pcm[:960006].astype(float)/32768, 1, 6)
        trial['tone_scan'] = scan_tones(preview)
    return trials



def ssb_trials(y, rate, band, out, index):
    """Produce both sideband listening hypotheses from observed band edges.

    Power quantiles estimate the lowest transmitted audio frequency, not a measured
    suppressed carrier. No inference of sideband or speech is made.
    """
    bandwidth = band['bandwidth_hz']
    if not 800 <= bandwidth <= 6500 or len(y) < rate*.1 or rate < 10000:
        return []
    original_length = len(y)
    y = np.asarray(y[:min(original_length, int(rate*10), 480000)])
    frequencies, power = signal.welch(y, rate, nperseg=min(4096, len(y)), return_onesided=False)
    order = np.argsort(frequencies)
    frequencies, power = frequencies[order], power[order]
    total = float(np.sum(power))
    if not np.isfinite(total) or total <= 1e-20:
        return []
    cumulative = np.cumsum(power)/total
    low, high = np.interp([.01, .99], cumulative, frequencies)
    center = band['offset_hz']
    hypotheses = [('USB', low-300), ('LSB', high+300)]
    taps = signal.firwin(257, 1350, fs=rate)
    audio_center = 1650
    time = np.arange(len(y))/rate
    trials = []
    for side, carrier in hypotheses:
        if abs(carrier)+3000 >= rate/2:
            continue
        direction = 1 if side == 'USB' else -1
        # Isolate only the requested 300–3000 Hz side of the assumed carrier.
        kernel = taps*np.exp(2j*np.pi*direction*audio_center*(np.arange(len(taps))-(len(taps)-1)/2)/rate)
        shifted = y*np.exp(-2j*np.pi*carrier*time)
        isolated = signal.fftconvolve(shifted, kernel, mode='same')
        audio = isolated.real
        filename = write_audio(audio, rate, out, f'signal-{index:03d}-ssb-{side.lower()}-candidate.wav')
        if filename:
            trials.append(dict(decoder='analog_ssb', family=f'BLU {side}', status='unvalidated_candidate',
                audio=filename, evidence=[], parameters=dict(sideband=side, audio_passband_hz=[300, 3000],
                carrier_offset_from_iq_hz=float(center+carrier),
                analyzed_seconds=len(y)/rate, duration_limited=len(y)<original_length,
                carrier_basis='channel_power_quantile_assuming_300_hz_low_audio',
                warning='carrier and sideband are hypotheses; pitch and intelligibility are not verified')))
    return trials

def decode_adsb(x, fs, max_candidates=2000, max_frames=100):
    """Envelope PPM receiver for clean DF17/18 captures. No general Mode S claim.

    Pulse energy is resampled to an 8 MS/s timing grid and integrated over
    half-symbols. There is no collision recovery or bit-error correction. CRC validates a recovered packet, not transmitter authenticity.
    """
    if fs < 2_000_000 or len(x) < fs * .00012:
        return {'decoder': 'adsb_1090es', 'status': 'not_applicable', 'frames': []}
    # Bound memory by processing overlapping chunks; preserve cross-chunk packets.
    frames, seen = [], set()
    candidates_examined = 0
    budget_exhausted = False
    chunk_size = 262144
    overlap = int(math.ceil(fs * .00015))
    timing_rate = 8_000_000
    ratio = Fraction(timing_rate / fs).limit_denominator(4096)
    for start in range(0, len(x), chunk_size):
        block = x[max(0, start-overlap):min(len(x), start+chunk_size+overlap)]
        offset = max(0, start-overlap)
        envelope_power = np.abs(block).astype(np.float64) ** 2
        power = signal.resample_poly(envelope_power, ratio.numerator, ratio.denominator)
        power = np.maximum(power, 0)
        if len(power) < 960:
            continue
        # Four 0.5 us preamble pulses, followed by 112 1 us PPM symbols.
        energy = np.convolve(power, np.ones(4)/4, mode='valid')
        high = np.array([0, 8, 28, 36])
        low = np.array([4,12,16,20,24,32,40,44,48,52,56,60])
        valid_length = len(energy)-956
        highs = sum(energy[k:k+valid_length] for k in high)/4
        lows = sum(energy[k:k+valid_length] for k in low)/12
        floor = max(float(np.median(energy)), 1e-12)
        positions = np.flatnonzero((highs > 3*np.maximum(lows, floor)) & (highs > 6*floor))
        for pos in positions:
            if candidates_examined >= max_candidates or len(frames) >= max_frames:
                budget_exhausted = True
                break
            candidates_examined += 1
            if np.min(energy[pos+high]) < highs[pos] * .35:
                continue
            starts = pos+64+8*np.arange(112)
            bits = energy[starts] > energy[starts+4]
            frame = np.packbits(bits).tobytes()
            df = frame[0] >> 3
            if df not in (17, 18) or mode_s_remainder(frame) != 0:
                continue
            sample = offset + int(round(pos * fs / timing_rate))
            # Same bytes may legitimately recur; deduplicate only overlap copies.
            key = (frame, int(round(sample / max(1, fs * .00001))))
            if key in seen:
                continue
            seen.add(key)
            fields = {'downlink_format': df, 'type_code': frame[4] >> 3,
                      'address_hex': frame[1:4].hex().upper()}
            if df == 17:
                fields['icao_hex'] = fields['address_hex']
            else:
                fields['control_field'] = frame[0] & 7
                fields['address_note'] = 'DF18 address semantics depend on control field'
            tc = fields['type_code']
            if 9 <= tc <= 18 and (df == 17 or (frame[0] & 7) in (0, 1)):
                altitude = (frame[5] << 4) | (frame[6] >> 4)
                if altitude & 0x10:
                    n = ((altitude & 0xFE0) >> 1) | (altitude & 0xF)
                    fields['barometric_altitude_ft'] = n * 25 - 1000
            frames.append({'hex': frame.hex().upper(), 'sample_start': sample,
                           'time_seconds': sample / fs, 'fields': fields,
                           'validation_scope': 'packet_integrity',
                           'evidence': [{'kind': 'mode_s_crc24', 'result': 'pass'}]})
        if budget_exhausted:
            break
    frames = enrich_adsb_frames(frames)
    return {'decoder': 'adsb_1090es', 'family': 'Mode S / ADS-B',
            'status': 'validated_frames' if frames else 'no_valid_frame',
            'frames': frames, 'candidates_examined': candidates_examined,
            'budget_exhausted': budget_exhausted, 'timing_grid_hz': timing_rate}
