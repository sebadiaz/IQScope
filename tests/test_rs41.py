"""Published raw/clear RS41 frames and an independent Gaussian-FSK transmitter."""
import binascii
import csv
from copy import deepcopy
import json
from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np
from scipy import signal

from iqscope_rs41 import checked_rs41_packet,ecef_position,search_rs41,whiten,write_rs41_artifacts

REFERENCE=json.loads((Path(__file__).parents[1]/'corpus/rs41-vectors.json').read_text())
WIRE=bytes.fromhex(REFERENCE['wire_examples'][0]['wire_hex'])


def fixture(fs=31250,offset=0,ppm=0,inverted=False,repeats=1,bad=False):
    wire=WIRE if not bad else WIRE[:120]+bytes([WIRE[120]^1])+WIRE[121:]
    # Independent literal on-air bytes from the published capture, not a call
    # to receiver whitening/CRC code. Forty preamble bytes precede the header.
    bits=np.array([0,1]*160+[int(bit) for value in wire for bit in f'{value:08b}'[::-1]])
    baud=4800*(1+ppm*1e-6);count=int(len(bits)*fs/baud)
    indices=np.clip(np.floor((np.arange(count)-.37)*baud/fs).astype(int),0,len(bits)-1)
    levels=2*bits[indices]-1;half=int(np.ceil(4*fs/baud));time=np.arange(-half,half+1)*baud/fs
    kernel=np.exp(-2*(np.pi*.5*time)**2/np.log(2));kernel/=kernel.sum()
    frequency=signal.convolve(np.pad(levels,(half,half),mode='edge'),kernel,mode='valid')*2400
    burst=np.exp(2j*np.pi*np.cumsum(frequency)/fs)
    if inverted:burst=burst.conj()
    x=np.zeros(int(fs*(repeats+.1)),complex)
    for repeat in range(repeats):
        start=int(fs*(.1+repeat));x[start:start+len(burst)]=burst
    x*=np.exp(2j*np.pi*offset*np.arange(len(x))/fs)
    rng=np.random.default_rng(4148);x+=.002*(rng.normal(size=len(x))+1j*rng.normal(size=len(x)))
    return x,fs


def changed_block(wire,kind,change):
    clear=bytearray(whiten(wire));pos=57
    while pos<len(clear):
        length=clear[pos+1]
        if clear[pos]==kind:
            body=bytearray(clear[pos+2:pos+2+length]);change(body)
            clear[pos+2:pos+2+length]=body;clear[pos+2+length:pos+4+length]=binascii.crc_hqx(body,0xffff).to_bytes(2,'little')
            return whiten(bytes(clear))
        pos+=length+4
    raise AssertionError('Missing block')


class RS41Tests(unittest.TestCase):
    def test_published_clear_and_wire_frames_match_independent_field_oracle(self):
        self.assertEqual(binascii.crc_hqx(b'123456789',0xffff),0x29b1)
        for vector in REFERENCE['vectors']:
            fields=checked_rs41_packet(whiten(bytes.fromhex(vector['clear_hex'])));oracle=vector['expected']
            self.assertEqual(fields['sonde_id'],oracle['id']);self.assertEqual(fields['frame_counter'],oracle['frame'])
            for ours,theirs,tolerance in [('latitude_deg','lat',1e-5),('longitude_deg','lon',1e-5),
                ('ellipsoid_height_m','alt',.001),('horizontal_speed_m_s','vel_h',1e-4),
                ('course_deg','heading',1e-4),('vertical_velocity_m_s','vel_v',1e-4),('battery_voltage_v','batt',1e-10)]:
                self.assertAlmostEqual(fields[ours],oracle[theirs],delta=tolerance)
            self.assertEqual(fields['satellites_used'],oracle['sats'])
            self.assertTrue(all(b['crc_valid'] for b in fields['blocks']))
        sample=REFERENCE['wire_examples'][0];fields=checked_rs41_packet(WIRE)
        self.assertEqual(fields['frame_counter'],sample['frame_counter'])
        self.assertAlmostEqual(fields['ellipsoid_height_m'],sample['ellipsoid_height_m'],delta=.01)

    def test_recovers_received_bytes_and_distinct_repetitions_from_gfsk(self):
        x,fs=fixture(repeats=2);trial=search_rs41(x,fs,[])
        self.assertEqual(len(trial['frames']),2,trial)
        self.assertEqual([f['hex'] for f in trial['frames']],[WIRE.hex()]*2)
        for index,frame in enumerate(trial['frames']):
            self.assertAlmostEqual(frame['time_seconds'],.1+320/4800+index,delta=2/4800)
            self.assertGreater(frame['timing']['phase_observations'],1)

    def test_sample_rates_carrier_translation_conjugation_and_clock_offsets(self):
        for fs,offset,inverted,ppm in [(24000,0,True,50),(48000,9000,False,-50),(192000,-35000,False,30)]:
            x,_=fixture(fs=fs,offset=offset,inverted=inverted,ppm=ppm)
            trial=search_rs41(x,fs,[dict(offset_hz=offset,bandwidth_hz=9000)])
            with self.subTest(fs=fs):self.assertEqual(trial['frames'][0]['hex'],WIRE.hex())

    def test_split_tones_select_a_channel_without_a_wide_band(self):
        x, fs = fixture(fs=48000, offset=12000)
        bands = [dict(offset_hz=f, bandwidth_hz=400) for f in (9680, 14320)]
        trial = search_rs41(x, fs, bands, max_channels=1)
        self.assertEqual([frame['hex'] for frame in trial['frames']], [WIRE.hex()])
        self.assertEqual(trial['channels_examined'][0]['offset_hz'], 12000)

    def test_crc_corruption_truncation_noise_and_tones_are_rejected(self):
        x,fs=fixture(bad=True);self.assertFalse(search_rs41(x,fs,[])['frames'])
        x,fs=fixture();self.assertFalse(search_rs41(x[:int(fs*.65)],fs,[])['frames'])
        t=np.arange(24000)/24000;rng=np.random.default_rng(31)
        for x in [np.zeros(len(t),complex),np.exp(2j*np.pi*2400*t),rng.normal(size=len(t))+1j*rng.normal(size=len(t))]:
            self.assertFalse(search_rs41(x,24000,[])['frames'])
        bad=bytearray(WIRE);bad[120]^=1
        with self.assertRaises(ValueError):checked_rs41_packet(bytes(bad))

    def test_header_format_and_unchecked_parity_scope_are_explicit(self):
        clear=bytearray(whiten(WIRE));clear[8]^=4
        fields=checked_rs41_packet(whiten(bytes(clear)))
        self.assertFalse(fields['rs_parity_checked']);self.assertEqual(fields['error_correction'],'none')
        self.assertEqual(fields['frame_counter'],5808)
        for pos in [0,56]:
            data=bytearray(WIRE);data[pos]^=1
            with self.assertRaises(ValueError):checked_rs41_packet(bytes(data))

    def test_zero_no_fix_stationary_velocity_and_geodesy_boundaries(self):
        for xyz,expected in [((6378137,0,0),(0,0,0)),((0,0,6356752.314245),(90,0,0))]:
            actual=ecef_position(*xyz)
            for a,b in zip(actual,expected):self.assertAlmostEqual(a,b,delta=.001)
        self.assertIsNone(ecef_position(0,0,0))
        nofix=changed_block(WIRE,0x7b,lambda b:b.__setitem__(18,0))
        fields=checked_rs41_packet(nofix);self.assertEqual(fields['position_status'],'no_fix');self.assertIsNone(fields['latitude_deg'])
        zero=changed_block(WIRE,0x7b,lambda b:b.__setitem__(slice(0,12),bytes(12)))
        self.assertEqual(checked_rs41_packet(zero)['position_status'],'invalid_ecef_or_height')
        still=changed_block(WIRE,0x7b,lambda b:b.__setitem__(slice(12,18),bytes(6)))
        self.assertEqual(checked_rs41_packet(still)['horizontal_speed_m_s'],0)
        self.assertIsNone(checked_rs41_packet(still)['course_deg'])

    def test_budgets_and_original_descrambled_json_exports(self):
        x,fs=fixture(repeats=2)
        self.assertFalse(search_rs41(x,fs,[],max_channels=0)['frames'])
        self.assertFalse(search_rs41(x,fs,[],max_syncs=0)['frames'])
        trial=search_rs41(x,fs,[],max_frames=1)
        self.assertEqual(len(trial['frames']),1)
        self.assertTrue(search_rs41(x,fs,[],max_seconds=1)['duration_limited'])
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory);write_rs41_artifacts(trial,out);frame=trial['frames'][0]
            self.assertEqual((out/frame['wire_artifact']).read_bytes(),WIRE)
            self.assertEqual((out/frame['descrambled_artifact']).read_bytes(),whiten(WIRE))
            self.assertEqual(json.loads((out/trial['artifact']).read_text()),trial)

    def test_missing_fix_is_empty_in_csv_and_has_no_map_point(self):
        no_fix = changed_block(WIRE, 0x7b, lambda body: body.__setitem__(18, 0))
        trial = {'frames': [{'hex': no_fix.hex(), 'time_seconds': 0.0}]}
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            write_rs41_artifacts(trial, out)
            with (out/trial['csv_artifact']).open(newline='') as stream:
                row, = csv.DictReader(stream)
            self.assertEqual(row['position_status'], 'no_fix')
            self.assertEqual(row['latitude_deg'], '')
            self.assertEqual(row['satellites_used'], '0')
            self.assertNotIn('geojson_artifact', trial)

    def test_catalogue_rechecks_crc_scope_fields_and_overlap(self):
        from iqscope_scan_events import ScanEventCatalogue
        from test_scan_events import report
        frame=dict(hex=WIRE.hex(),crc_valid=True,time_seconds=.2,time_end_seconds=.2+320*8/4800,
                   channel=dict(offset_hz=1000),fields={'sonde_id':'forged'})
        bad=deepcopy(frame);raw=bytearray(WIRE);raw[120]^=1;bad['hex']=bytes(raw).hex()
        catalogue=ScanEventCatalogue(31250,0)
        catalogue.observe(report([frame,bad,dict(frame,crc_valid=False)],decoder='rs41_gfsk',end=31250),1,'window-001')
        second=dict(frame,time_seconds=.1,time_end_seconds=.1+320*8/4800)
        catalogue.observe(report([second],decoder='rs41_gfsk',start=3125,end=34375),2,'window-002')
        snapshot=catalogue.snapshot();self.assertEqual(snapshot['event_count'],1)
        self.assertEqual(snapshot['rejected_observations'],2)
        event=snapshot['events'][0];self.assertEqual(event['fields']['sonde_id'],'K1930293')
        self.assertEqual(event['observation_count'],2);self.assertEqual(event['hex'],WIRE.hex())
        self.assertIn('unchecked_rs_parity',event['byte_scope'])


if __name__=='__main__':unittest.main()
