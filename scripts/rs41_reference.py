"""Pinned original RS41 IQ regression and independent no-ECC frame comparison."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from iqscope import analyze, read_iq
from iqscope_formats import read_wave_iq, wave_layout
from iqscope_rs41 import checked_rs41_packet, whiten
from sdrangel_corpus import download_prefix


def independent_oracle(root, reference, x, fs):
    """Compile pinned external sources only for this development check."""
    src = root/'oracle-source'
    src.mkdir(exist_ok=True)
    for name, digest in reference['oracle_sources'].items():
        path = src/name
        if not path.exists():
            request = urllib.request.Request(
                f"https://raw.githubusercontent.com/rs1729/RS/{reference['oracle_pin']}/demod/mod/{name}",
                headers={'User-Agent': 'IQScope-RS41-reference'})
            with urllib.request.urlopen(request, timeout=30) as response:
                path.write_bytes(response.read(150001))
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError('Independent decoder source changed: '+name)
    binary = (root/'rs41mod').resolve()
    subprocess.run(['gcc', '-O2', 'rs41mod.c', 'demod_mod.c', 'bch_ecc_mod.c', '-lm', '-o', str(binary)],
                   cwd=src, check=True, timeout=40)
    wav = root/'oracle-input.wav'
    values = np.column_stack((x.real, x.imag))
    wavfile.write(wav, int(fs), np.rint(values*32768).clip(-32768, 32767).astype('<i2'))
    args = [str(binary), '--IQ', str(reference['oracle_offset_hz']/fs), '--lpIQ']
    raw = subprocess.run(args+['-r', str(wav.resolve())], capture_output=True, text=True, check=True, timeout=40)
    decoded = subprocess.run(args+['--json', str(wav.resolve())], capture_output=True, text=True, check=True, timeout=40)
    (root/'oracle.log').write_text(raw.stdout+raw.stderr+decoded.stdout+decoded.stderr)
    frames = [line.split()[0].lower() for line in raw.stdout.splitlines()
              if line.split() and re.fullmatch(r'[0-9a-fA-F]{640}|[0-9a-fA-F]{1036}', line.split()[0])]
    messages = [json.loads(line) for line in decoded.stdout.splitlines() if line.startswith('{')]
    if frames != reference['oracle_raw_no_ecc_clear_hex'] or messages != reference['oracle_json_with_native_ecc']:
        raise AssertionError('Independent RF decoder differs from the pinned original-IQ outputs')
    return frames, messages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache-root', type=Path, default=Path('corpus-cache/rs41'))
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--build-oracle', action='store_true')
    args = parser.parse_args()
    reference = json.loads((Path(__file__).resolve().parents[1]/'corpus/rs41-reference.json').read_text())
    root = args.cache_root
    root.mkdir(parents=True, exist_ok=True)
    source = root/'source-prefix.wav'
    provenance_path = root/'provenance.json'
    provenance = json.loads(provenance_path.read_text()) if provenance_path.exists() else {}
    if not source.exists():
        if args.offline:
            raise ValueError('Pinned original RS41 IQ is absent')
        name, data, received = download_prefix(reference['archive_url'], reference['iq_prefix_limit'])
        if name != reference['archive_member']:
            raise ValueError('Original RS41 archive member changed')
        source.write_bytes(data)
        provenance.update(archive_member=name, compressed_bytes_received=received)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != reference['iq_sha256'] or source.stat().st_size != reference['iq_bytes']:
        raise ValueError('Original RS41 IQ changed; review provenance before accepting new bytes')
    x, fs, center = read_wave_iq(source, seconds=reference['seconds'], allow_prefix=True)
    if (fs, center) != (reference['sample_rate'], reference['center_frequency_hz']):
        raise AssertionError('RS41 source WAV header changed')
    data_path = root/'source.sigmf-data'
    meta_path = root/'source.sigmf-meta'
    x.astype('<c8').tofile(data_path)
    meta_path.write_text(json.dumps({'global': {'core:datatype': 'cf32_le', 'core:sample_rate': fs, 'core:version': '1.2.0'},
        'captures': [{'core:sample_start': 0, 'core:frequency': center}], 'annotations': []}, indent=2))
    restored, rate, frequency = read_iq(meta_path, limit_seconds=reference['seconds'])
    if rate != fs or frequency != center or not np.array_equal(x, restored):
        raise AssertionError('Original RS41 SigMF roundtrip changed IQ')
    report = analyze(meta_path, root/'results', seconds=reference['seconds'])
    trial = next(t for t in report['wideband_trials'] if t['decoder'] == 'rs41_gfsk')
    if [f['fields']['frame_counter'] for f in trial['frames']] != reference['expected_frame_counters']:
        raise AssertionError('Original-IQ RS41 frame baseline changed')
    raw, messages = (independent_oracle(root, reference, x, fs) if args.build_oracle else
        (reference['oracle_raw_no_ecc_clear_hex'], reference['oracle_json_with_native_ecc']))
    checked_raw = {}
    for hex_value in raw:
        clear = bytes.fromhex(hex_value)
        try:
            fields = checked_rs41_packet(whiten(clear))
        except ValueError:
            continue
        checked_raw[(fields['sonde_id'], fields['frame_counter'])] = clear
    lookup = {(m['id'], m['frame']): m for m in messages}
    comparisons = []
    for frame, expected_hash in zip(trial['frames'], reference['expected_wire_sha256']):
        wire = bytes.fromhex(frame['hex'])
        if hashlib.sha256(wire).hexdigest() != expected_hash:
            raise AssertionError('Selected original-IQ received hypothesis changed')
        fields = checked_rs41_packet(wire)
        key = (fields['sonde_id'], fields['frame_counter'])
        independent_clear = checked_raw[key]
        clear = whiten(wire)
        # Exact independently received protected data; unverified RS parity can differ.
        if clear[:8] != independent_clear[:8] or clear[56:] != independent_clear[56:]:
            raise AssertionError('Independent no-ECC RF decoder disagrees on protected data')
        errors = {}
        for ours, theirs, tolerance in [('latitude_deg', 'lat', 1e-5), ('longitude_deg', 'lon', 1e-5),
                ('ellipsoid_height_m', 'alt', .001), ('horizontal_speed_m_s', 'vel_h', 1e-4),
                ('course_deg', 'heading', 1e-4), ('vertical_velocity_m_s', 'vel_v', 1e-4), ('battery_voltage_v', 'batt', 1e-10)]:
            error = abs(fields[ours]-lookup[key][theirs])
            if error > tolerance:
                raise AssertionError('Independent RS41 field differs: '+ours)
            errors[ours] = error
        for artifact, expected in [('wire_artifact', wire), ('descrambled_artifact', clear)]:
            if (root/'results'/frame[artifact]).read_bytes() != expected:
                raise AssertionError('RS41 byte export changed')
        comparisons.append(dict(sonde_id=key[0], frame_counter=key[1], field_errors=errors,
            protected_data_matches_no_ecc_oracle=True, full_frame_matches_no_ecc_oracle=clear == independent_clear,
            unchecked_parity_differing_byte_offsets=[i for i in range(8, 56) if clear[i] != independent_clear[i]]))
    if json.loads((root/'results'/trial['artifact']).read_text()) != trial:
        raise AssertionError('RS41 JSON export changed')
    provenance.update(source_page=reference['source_page'], archive_url=reference['archive_url'],
        excerpt_bytes=source.stat().st_size, excerpt_sha256=digest, layout=wave_layout(source, True),
        samples=len(x), sample_rate=fs, center_frequency_hz=center, whole_archive_verified=False,
        sigmf_roundtrip_exact=True, scope=reference['scope'])
    provenance_path.write_text(json.dumps(provenance, indent=2))
    summary = dict(original_rf_iq_tested=True, hardware_tested=False, native_frames=len(trial['frames']),
        native_frame_counters=reference['expected_frame_counters'],
        independent_no_ecc_payload_crc_valid_frames=len(checked_raw),
        independent_decoder='freshly compiled pinned rs1729/RS' if args.build_oracle else 'frozen pinned rs1729/RS original-IQ outputs',
        oracle_pin=reference['oracle_pin'], own_error_correction=False, rs_parity_checked=False,
        comparisons=comparisons, scope=reference['scope'])
    (root/'summary.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
