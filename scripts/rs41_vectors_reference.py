"""Check published RS41 byte vectors; optional independent compiled field oracle.

This script does not receive original RF IQ. Do not label its output an IQ oracle.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from iqscope_rs41 import checked_rs41_packet,whiten


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=Path('corpus-cache/rs41-vectors'))
    parser.add_argument('--oracle',type=Path,help='Pinned rs1729/RS rs41mod executable; byte/field comparison only')
    args=parser.parse_args();args.out.mkdir(parents=True,exist_ok=True)
    reference=json.loads((Path(__file__).resolve().parents[1]/'corpus/rs41-vectors.json').read_text())
    clear=[bytes.fromhex(v['clear_hex']) for v in reference['vectors']]
    # Verify original payload CRCs BEFORE an upstream oracle can apply its FEC.
    fields=[checked_rs41_packet(whiten(frame)) for frame in clear]
    if args.oracle:
        source=args.out/'published-frames.txt';source.write_text('\n'.join(frame.hex() for frame in clear)+'\n')
        result=subprocess.run([str(args.oracle.resolve()),'--rawhex','--json',str(source.resolve())],
                              capture_output=True,text=True,check=True,timeout=20)
        (args.out/'oracle.log').write_text(result.stdout+result.stderr)
        oracle=[json.loads(line) for line in result.stdout.splitlines() if line.startswith('{')]
        if len(oracle)!=len(fields):raise AssertionError('Independent field oracle count differs')
    else:oracle=[v['expected'] for v in reference['vectors']]
    comparisons=[]
    for ours,theirs in zip(fields,oracle):
        if (ours['sonde_id'],ours['frame_counter'])!=(theirs['id'],theirs['frame']):raise AssertionError('RS41 status differs')
        errors={}
        for left,right,tolerance in [('latitude_deg','lat',1e-5),('longitude_deg','lon',1e-5),
                ('ellipsoid_height_m','alt',.001),('horizontal_speed_m_s','vel_h',1e-4),
                ('course_deg','heading',1e-4),('vertical_velocity_m_s','vel_v',1e-4),('battery_voltage_v','batt',1e-10)]:
            difference=abs(ours[left]-theirs[right]);errors[left]=difference
            if difference>tolerance:raise AssertionError(f'RS41 field {left} differs')
        comparisons.append(dict(sonde_id=ours['sonde_id'],frame_counter=ours['frame_counter'],errors=errors))
    proof=dict(source=reference['source'],oracle_pin=reference['oracle_pin'],
        oracle='compiled rs1729/RS rs41mod' if args.oracle else 'frozen rs1729/RS field outputs',
        frames=len(fields),comparisons=comparisons,
        vector_sha256=[hashlib.sha256(frame).hexdigest() for frame in clear],
        own_payload_crc_checked=True,own_error_correction=False,original_rf_iq_tested=False,
        scope='Independent byte/field interpretation of published frames only; synthetic IQ tests run separately, no original IQ or hardware validation claimed.')
    (args.out/'proof.json').write_text(json.dumps(proof,indent=2));print(json.dumps(proof))


if __name__=='__main__':main()
