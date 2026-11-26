"""Strict RS41 GFSK reception and checked block fields; no RS correction or bit repair."""
import binascii
import csv
import json
import math
from pathlib import Path
import re
import struct

import numpy as np
from scipy import signal

# Published protocol facts: rs1729/RS rs41/rs41.txt, ce448555d34da5ca01f1a526e838c4f7be464481.
MASK=bytes.fromhex('96833e51b14908983205590ef944c6262160c2ea795d6da15469470cdce85cf1'
                  'f776827f0799a22c937c3063f5102e61d0bcb4b606aaf423786e3baebf7b4cc1')
WIRE_HEADER=bytes.fromhex('10b6ca11229612f8')
CLEAR_HEADER=bytes.fromhex('8635f44093df1a60')
HEADER_BITS=''.join(f'{b:08b}'[::-1] for b in WIRE_HEADER)
BAUD=4800


def whiten(data):
    """The fixed XOR whitening is its own inverse, not encryption."""
    return bytes(value^MASK[index%64] for index,value in enumerate(data))


def ecef_position(x,y,z):
    """WGS-84 fixed-point latitude and normal-projection ellipsoidal height."""
    a=6378137.;e2=(1/298.257223563)*(2-1/298.257223563)
    radius=math.hypot(x,y,z)
    if not 5000000<=radius<=8000000:return None
    p=math.hypot(x,y);lon=math.atan2(y,x);lat=math.atan2(z,p*(1-e2))
    for _ in range(8):
        n=a/math.sqrt(1-e2*math.sin(lat)**2)
        lat=math.atan2(z+e2*n*math.sin(lat),p)
    height=p*math.cos(lat)+z*math.sin(lat)-a*math.sqrt(1-e2*math.sin(lat)**2)
    if not -1000<=height<=80000:return None
    return math.degrees(lat),math.degrees(lon),height


def checked_rs41_packet(wire):
    """Validate every complete block payload CRC and parse supported fields.

    Sync, format and block layout are checked structurally. The 48 Reed-Solomon
    bytes are retained but not verified. No received values are corrected.
    """
    if not isinstance(wire,bytes) or len(wire) not in (320,518) or wire[:8]!=WIRE_HEADER:
        raise ValueError('Invalid RS41 received header or frame length')
    data=whiten(wire)
    if data[56]!=(0x0f if len(data)==320 else 0xf0):raise ValueError('Unsupported RS41 frame format marker')
    pos=57;blocks=[];payloads={};lengths={0x79:40,0x7a:42,0x7b:21,0x7c:30,0x7d:89}
    while pos<len(data):
        if pos+4>len(data):raise ValueError('Truncated RS41 block header')
        kind,length=data[pos:pos+2];end=pos+length+4
        if end>len(data):raise ValueError('Truncated RS41 block data or CRC')
        body=data[pos+2:pos+2+length];received=int.from_bytes(data[end-2:end],'little')
        calculated=binascii.crc_hqx(body,0xffff)
        if calculated!=received:raise ValueError('Invalid RS41 block CRC-16/CCITT-FALSE')
        if kind in lengths and (length!=lengths[kind] or kind in payloads):
            raise ValueError('Unsupported or duplicated RS41 known block layout')
        if kind==0x76 and (any(body) or end!=len(data)):
            raise ValueError('Unsupported RS41 zero-padding block')
        if kind in lengths:payloads[kind]=body
        blocks.append(dict(offset=pos,type_hex=f'{kind:02X}',payload_length=length,payload_hex=body.hex(),
                           received_crc=received,calculated_crc=calculated,crc_valid=True))
        pos=end
    if not blocks or blocks[0]['type_hex']!='79' or blocks[0]['payload_length']!=40 or 0x79 not in payloads:
        raise ValueError('RS41 status block must lead the data')
    status=payloads[0x79]
    if re.fullmatch(rb'[A-Z][0-9]{7}',status[2:10]) is None:raise ValueError('Unsupported RS41 identifier layout')
    fields=dict(sonde_id=status[2:10].decode('ascii'),frame_counter=int.from_bytes(status[:2],'little'),
        frame_format='standard' if len(data)==320 else 'extended',frame_bytes=len(data),
        battery_raw_tenths_volt=status[10],battery_voltage_v=status[10]/10,
        calibration_subframe_index=status[23],calibration_subframe_hex=status[24:40].hex(),
        blocks=blocks,checked_block_count=len(blocks),rs_parity_checked=False,error_correction='none',
        position_status='not_present_in_supported_blocks',height_reference='WGS84 ellipsoid, not mean sea level')
    if 0x7a in payloads:
        body=payloads[0x7a]
        fields.update(measurement_raw_u24=[int.from_bytes(body[i:i+3],'little') for i in range(0,36,3)],
            measurement_status='raw counts only; no temperature, humidity or pressure calibration reconstructed')
    if 0x7c in payloads:
        body=payloads[0x7c];week=int.from_bytes(body[:2],'little');tow=int.from_bytes(body[2:6],'little')
        fields.update(gps_week=week,gps_time_of_week_ms=tow,
            gps_time_status='reported_gps_time_not_utc' if week>0 and tow<604800000 else 'not_available_or_out_of_range')
    if 0x7b in payloads:
        body=payloads[0x7b];raw=struct.unpack_from('<iii',body);vel=struct.unpack_from('<hhh',body,12)
        xyz=[v/100 for v in raw];velocity=[v/100 for v in vel];sats=body[18]
        position=ecef_position(*xyz)
        fields.update(ecef_position_cm=list(raw),ecef_position_m=xyz,ecef_velocity_cm_s=list(vel),
            ecef_velocity_m_s=velocity,satellites_used=sats,speed_accuracy_raw=body[19],pdop_raw=body[20],
            latitude_deg=None,longitude_deg=None,ellipsoid_height_m=None,
            position_status='no_fix' if sats<4 else 'invalid_ecef_or_height' if position is None else 'reported')
        if fields['position_status']=='reported':
            lat,lon,height=position;phi=math.radians(lat);lam=math.radians(lon);vx,vy,vz=velocity
            east=-math.sin(lam)*vx+math.cos(lam)*vy
            north=-math.sin(phi)*math.cos(lam)*vx-math.sin(phi)*math.sin(lam)*vy+math.cos(phi)*vz
            up=math.cos(phi)*math.cos(lam)*vx+math.cos(phi)*math.sin(lam)*vy+math.sin(phi)*vz
            speed=math.hypot(east,north)
            fields.update(latitude_deg=lat,longitude_deg=lon,ellipsoid_height_m=height,
                north_velocity_m_s=north,east_velocity_m_s=east,vertical_velocity_m_s=up,
                horizontal_speed_m_s=speed,course_deg=math.degrees(math.atan2(east,north))%360 if speed>=.01 else None)
    return fields


def _frontend(x,fs,offset):
    mixed = x*np.exp(-2j*np.pi*offset*np.arange(len(x))/fs)
    down = max(1, int(fs/48000))
    rate = fs/down
    y = signal.resample_poly(mixed, 1, down) if down > 1 else mixed
    cutoff = 5000
    y = signal.convolve(y, signal.firwin(129, cutoff, fs=rate), mode='same')

    # Compare noncoherent tone magnitudes over approximately one symbol.
    # Both odd, centered kernels put the decision at the input sample time.
    half_width = max(1, round(rate/(2*BAUD)))
    taps = np.arange(-half_width, half_width+1)
    tone = np.exp(2j*np.pi*(BAUD/2)*taps/rate)
    high = np.abs(signal.convolve(y, tone, mode='same'))
    low = np.abs(signal.convolve(y, tone.conj(), mode='same'))
    total = high+low
    contrast = np.divide(high-low, total, out=np.zeros_like(total), where=total>0)
    return contrast, rate, dict(tuning_offset_hz=float(offset), input_sample_rate=float(fs),
        sample_rate=float(rate), decimation=down, channel_cutoff_hz=cutoff,
        tone_deviation_hz=BAUD/2, correlation_samples=len(tone),
        filter_delay_compensated=True, edge_padding='zero')


def search_rs41(x,fs,bands,center_hz=0,max_channels=4,max_seconds=10,max_frames=64,max_syncs=2048):
    result=dict(decoder='rs41_gfsk',family='RS41 / GFSK',frames=[],channels_examined=[],
        validation_scope='Exact sync and format, complete block layout and every payload CRC-16; RS parity/header bytes excluded from CRC coverage, no error correction or authentication',
        budgets=dict(channels=min(4,max(0,max_channels)),seconds=min(10,max(0,max_seconds)),input_samples=8000000,
                     frames=min(64,max(0,max_frames)),sync_headers=min(2048,max(0,max_syncs)),sample_phases=32),
        limitations=['20 kS/s to 2.4 MS/s complex IQ; four stationary spectral/baseband hypotheses, ten seconds or eight million samples.',
            'Nominal 4800-baud GFSK, 32 sampling phases, both polarities, exact 64-bit sync; no adaptive timing/carrier loop or collisions recovery.',
            'Standard 320-byte and extended 518-byte received frames; strict all-block payload CRC, no bit repair or Reed-Solomon checking/correction.',
            'CRC excludes sync, format/block headers and RS parity; raw received and descrambled bytes retained, no sender or GPS authentication.',
            'Partial legacy status/GPS-info/GPS-position fields and raw measurement counts; no full calibration, UTC conversion, temperature/humidity/pressure or decryption.',
            'Per-window decoding only; no calibration collection, flight tracking or cross-window GNSS state.'])
    if (not math.isfinite(fs) or not 20000<=fs<=2400000 or not math.isfinite(center_hz)
            or not np.iscomplexobj(x) or np.ndim(x)!=1 or len(x)<fs*.6):return dict(result,status='not_applicable')
    count=min(len(x),int(fs*result['budgets']['seconds']),8000000);samples=np.asarray(x[:count])
    if len(samples)<fs*.6 or not np.all(np.isfinite(samples)):return dict(result,status='not_applicable')
    offsets=[]
    for b in sorted(bands,key=lambda b:b.get('spectral_snr_db',0),reverse=True):
        offset=b.get('offset_hz',float('nan'))
        if (3500<=b.get('bandwidth_hz',0)<=20000 and math.isfinite(offset)
                and abs(offset)+5000<fs/2 and all(abs(offset-v)>2000 for v in offsets)):offsets.append(float(offset))
    # On weaker bursts the occupancy detector can split the two FSK tones.
    # Rank narrow peaks by SNR and try their midpoint if the separation fits.
    peaks = sorted((b for b in bands if 0 < b.get('bandwidth_hz', 0) < BAUD/2
                    and math.isfinite(b.get('offset_hz', float('nan')))),
                   key=lambda b: b.get('spectral_snr_db', 0), reverse=True)[:16]
    for index, left in enumerate(peaks):
        for right in peaks[:index]:
            delta = abs(left['offset_hz'] - right['offset_hz'])
            if abs(delta - BAUD) > BAUD/8:
                continue
            midpoint = (left['offset_hz'] + right['offset_hz'])/2
            if abs(midpoint)+5000 < fs/2 and all(abs(midpoint-v)>2000 for v in offsets):
                offsets.append(float(midpoint))
    if fs<=96000 and all(abs(v)>2000 for v in offsets):offsets.append(0.)
    selected=offsets[:result['budgets']['channels']];examined=0;rejected=0;truncated=0;exhausted=False
    for channel_index,offset in enumerate(selected):
        if len(result['frames'])>=result['budgets']['frames'] or examined>=result['budgets']['sync_headers']:exhausted=True;break
        levels,rate,frontend=_frontend(samples,fs,offset);step=rate/BAUD;grid=np.arange(len(levels));phases=0;used=0;accepted=0
        quota=max(1,(result['budgets']['sync_headers']-examined)//(len(selected)-channel_index))
        channel=dict(frontend,offset_hz=offset,frequency_hz=float(center_hz+offset),rf_center_known=center_hz!=0,
                     frequency_estimate='spectral center or baseband hypothesis, not an authenticated transmitter')
        for phase in np.arange(32)*step/32:
            if used>=quota or len(result['frames'])>=result['budgets']['frames']:exhausted=True;break
            phases+=1;times=np.arange(phase,len(levels)-1,step);values=np.interp(times,grid,levels)
            for polarity in (1,-1):
                bits=bytes((values*polarity>0).astype('u1')+48).decode('ascii');cursor=0
                while used<quota and len(result['frames'])<result['budgets']['frames']:
                    pos=bits.find(HEADER_BITS,cursor)
                    if pos<0:break
                    cursor=pos+1;used+=1;examined+=1
                    if pos+57*8>len(bits):truncated+=1;continue
                    def received(length):return np.packbits(np.frombuffer(bits[pos:pos+length*8].encode(),dtype='u1')&1,bitorder='little').tobytes()
                    marker=received(57)[56]^MASK[56]
                    length=320 if marker==0x0f else 518 if marker==0xf0 else 0
                    if not length:rejected+=1;continue
                    if pos+length*8>len(bits):truncated+=1;continue
                    wire=received(length)
                    try:fields=checked_rs41_packet(wire)
                    except ValueError:rejected+=1;continue
                    time=float((phase+(pos-.5)*step)/rate);end=time+length*8/BAUD
                    if time<0 or end>count/fs:truncated+=1;continue
                    score=float(np.percentile(abs(values[pos:pos+length*8]),10))
                    frame=dict(decoder='rs41_gfsk',hex=wire.hex(),crc_valid=True,fields=fields,
                        time_seconds=time,time_end_seconds=end,channel=channel.copy(),frontend='gfsk_tone_correlation',
                        timing=dict(nominal_baud=BAUD,sample_phase=float(phase),sample_rate=float(rate),polarity=polarity,
                            tone_contrast_p10=score,phase_observations=1,
                            selection='largest 10th-percentile absolute normalized tone contrast among phases with identical checked data'),
                        validation_scope=result['validation_scope'])
                    previous=next((f for f in result['frames'] if f['hex'][112:]==wire.hex()[112:]
                        and abs(f['time_seconds']-time)<2/BAUD and abs(f['channel']['offset_hz']-offset)<1500),None)
                    if previous:
                        seen=previous['timing']['phase_observations']+1
                        if score>previous['timing']['tone_contrast_p10']:previous.update(frame)
                        previous['timing']['phase_observations']=seen
                    else:result['frames'].append(frame);accepted+=1
        result['channels_examined'].append(dict(channel,sample_phases_examined=phases,sync_headers_examined=used,
            sync_header_budget=quota,accepted_frames=accepted,budget_exhausted=used>=quota))
    result['frames'].sort(key=lambda f:f['time_seconds'])
    return dict(result,status='validated_frames' if result['frames'] else 'no_valid_frames',analyzed_seconds=count/fs,
        duration_limited=count<len(x),deferred_channel_count=max(0,len(offsets)-len(selected)),
        sync_headers_examined=examined,rejected_frames=rejected,truncated_frames=truncated,budget_exhausted=exhausted)


def write_rs41_artifacts(trial,out):
    if not trial['frames']:return
    out=Path(out)
    columns = ('time_seconds', 'sonde_id', 'frame_counter', 'position_status', 'latitude_deg',
               'longitude_deg', 'ellipsoid_height_m', 'satellites_used', 'horizontal_speed_m_s',
               'vertical_velocity_m_s', 'course_deg', 'battery_voltage_v')
    rows = []
    points = []
    for index,frame in enumerate(trial['frames'],1):
        wire = bytes.fromhex(frame['hex'])
        fields = checked_rs41_packet(wire)
        row = {name: fields.get(name) for name in columns}
        row['time_seconds'] = frame['time_seconds']
        rows.append(row)
        if fields['position_status'] == 'reported':
            points.append({
                'type': 'Feature',
                'geometry': {'type': 'Point', 'coordinates': [
                    fields['longitude_deg'], fields['latitude_deg'], fields['ellipsoid_height_m']]},
                'properties': {key: row[key] for key in ('sonde_id', 'frame_counter', 'time_seconds')},
            })
        frame['wire_artifact']=f'rs41-frame-{index:03d}.bin';frame['descrambled_artifact']=f'rs41-descrambled-{index:03d}.bin'
        (out/frame['wire_artifact']).write_bytes(wire);(out/frame['descrambled_artifact']).write_bytes(whiten(wire))
    trial['csv_artifact'] = 'rs41-telemetry.csv'
    with (out/trial['csv_artifact']).open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    if points:
        trial['geojson_artifact'] = 'rs41-positions.geojson'
        collection = {'type': 'FeatureCollection', 'features': points}
        (out/trial['geojson_artifact']).write_text(json.dumps(collection), encoding='utf-8')
    trial['artifact']='rs41-frames.json';(out/trial['artifact']).write_text(json.dumps(trial,indent=2))
