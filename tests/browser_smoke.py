"""Real-browser smoke test; run separately from unit tests on a loopback-capable host."""
from pathlib import Path
import json
import csv
import io
import zipfile
import subprocess
import os
import sys
import tempfile
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin

from playwright.sync_api import sync_playwright, expect


def main():
    port = 18765
    process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'browser_live_server:create_app',
                                '--factory', '--host', '127.0.0.1', '--port', str(port)],
                                env={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parent)+os.pathsep+os.environ.get('PYTHONPATH','')})
    browser = None
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/capabilities', timeout=1) as response:
                    if response.status == 200:
                        break
            except (urllib.error.URLError, TimeoutError):
                time.sleep(.1)
        else:
            raise RuntimeError('Web server did not start')
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, executable_path=os.environ.get('IQSCOPE_CHROMIUM_EXECUTABLE'))
            page = browser.new_page(viewport={'width':1280, 'height':1000},accept_downloads=True)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                page.goto(f'http://127.0.0.1:{port}')
                page.get_by_role('button', name='Essayer la démo synthétique').click()
                expect(page.locator("#status-text")).to_have_text(re.compile("^Analyse terminée"), timeout=30000)
                assert page.locator('#metric-signals').inner_text() == '2'
                assert page.locator('#metric-frames').inner_text() == '0'
                demo_report = page.request.get(urljoin(page.url, page.locator('#download').get_attribute('href'))).json()
                with page.expect_download() as spectral_download:
                    page.locator('.signal-measurements-download').click()
                with Path(spectral_download.value.path()).open(newline='') as stream:
                    spectral_rows = list(csv.DictReader(stream))
                assert len(spectral_rows) == len(demo_report['signals']) == 2
                for row, band in zip(spectral_rows, demo_report['signals']):
                    assert int(row['id']) == band['id']
                    assert float(row['offset_hz']) == band['offset_hz']
                    assert float(row['frequency_hz']) == demo_report['center_frequency_hz'] + band['offset_hz']
                    assert float(row['spectral_contrast_db']) == band['spectral_snr_db']
                page.locator('.signal > summary').last.click()
                assert page.locator('audio').count() >= 1
                assert page.locator('#download').is_visible()
                page.get_by_role('button',name='Voir les capacités').click()
                expect(page.get_by_role('dialog')).to_be_visible()
                page.get_by_role('button',name='Fermer').click()
                page.get_by_role('button',name='Explorer les jeux de données').click()
                expect(page.locator('#dataset-dialog')).to_be_visible()
                expect(page.locator('#dataset-list .capability')).to_have_count(21)
                expect(page.locator('#dataset-list .recording')).to_have_count(5)
                expect(page.get_by_role('button',name='Analyser l’extrait NOAA-15 (SARSAT-7) PDS')).to_be_visible()
                expect(page.locator('#dataset-list .recording').first).to_contain_text('250 kéch/s')
                page.get_by_role('button',name='Fermer le catalogue').click()
                import numpy as np
                with tempfile.TemporaryDirectory() as directory:
                    raw = Path(directory) / 'spectral-scan.cf32'
                    fs = 24000
                    t = np.arange(12000) / fs
                    rng = np.random.default_rng(42)
                    noise = .05 * (rng.normal(size=len(t)) + 1j*rng.normal(size=len(t)))
                    (np.exp(2j*np.pi*4200*t) + noise).astype('<c8').tofile(raw)
                    previous_rate = page.locator('#file-rate').input_value()
                    previous_seconds = page.locator('#seconds').input_value()
                    previous_limit = page.locator('#scan-limit').input_value()
                    page.locator('#iq-file').set_input_files(str(raw))
                    page.locator('#file-rate').fill(str(fs))
                    page.locator('#seconds').fill('0.2')
                    page.locator('#scan-limit').fill('2')
                    page.locator('#auto-scan').check()
                    page.get_by_role('button', name='Analyser automatiquement').click()
                    expect(page.locator('.scan-window-row')).to_have_count(2, timeout=30000)
                    with page.expect_download() as scan_download:
                        page.get_by_role('link', name='Télécharger les mesures spectrales du parcours (CSV)').click()
                    with Path(scan_download.value.path()).open(newline='') as stream:
                        rows = list(csv.DictReader(stream))
                    assert {r['window_index'] for r in rows} == {'1', '2'}
                    assert {r['window_start_sample'] for r in rows} == {'0', '2400'}
                    assert all(r['frequency_hz'] == '' for r in rows)
                    for index in ('1', '2'):
                        assert any(abs(float(r['offset_hz']) - 4200) < 100
                                   for r in rows if r['window_index'] == index)
                    page.locator('#auto-scan').uncheck()
                    page.locator('#file-rate').fill(previous_rate)
                    page.locator('#seconds').fill(previous_seconds)
                    page.locator('#scan-limit').fill(previous_limit)
                # Published ADS-B messages on independent synthetic PPM IQ.
                from test_adsb_fields import reference_aircraft_iq
                with tempfile.TemporaryDirectory() as adsb_directory:
                    adsb_path = Path(adsb_directory)/'aircraft.cf32'
                    reference_aircraft_iq().astype('<c8').tofile(adsb_path)
                    previous_rate = page.locator('#file-rate').input_value()
                    page.locator('#iq-file').set_input_files(str(adsb_path))
                    page.locator('#file-rate').fill('2000000')
                    page.get_by_role('button', name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'), timeout=30000)
                    expect(page.locator('#metric-frames')).to_have_text('3')
                    expect(page.locator('.system-summary-item')).to_have_count(1)
                    expect(page.locator('.system-summary-item')).to_contain_text('Mode S / ADS-B · 3 observation(s) · CRC-24')
                    expect(page.locator('.adsb-callsign')).to_contain_text('KLM1023')
                    expect(page.locator('.adsb-position')).to_contain_text('52.25720')
                    expect(page.locator('.adsb-position')).to_contain_text('3.91937')
                    expect(page.locator('.adsb-position-pending')).to_have_count(1)
                    Path('browser-artifacts').mkdir(exist_ok=True)
                    page.screenshot(path='browser-artifacts/adsb-fields.png', full_page=True)
                    page.locator('#auto-scan').check()
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Parcours terminé'),timeout=30000)
                    expect(page.locator('.scan-event')).to_have_count(3)
                    page.locator('#scan-event-family').select_option('Mode S / ADS-B')
                    expect(page.locator('.scan-event').first).to_contain_text('40621D')
                    search = page.locator('#scan-event-search')
                    mode = page.locator('#scan-search-mode')
                    search.fill('40621d')
                    expect(page.locator('.scan-event')).to_have_count(2)
                    expect(page.locator('#scan-search-result')).to_contain_text('2 événement(s) affiché(s) sur 3')
                    search.fill('40621D ADS-B')
                    expect(page.locator('.scan-event')).to_have_count(2)
                    search.fill('4840d6')
                    expect(page.locator('.scan-event')).to_have_count(1)
                    mode.select_option('hex')
                    search.fill('8d 40 62')
                    expect(page.locator('.scan-event')).to_have_count(2)
                    from test_adsb_fields import ODD, EVEN, IDENT
                    assert all(b'\xd4' not in raw for raw in (ODD, EVEN, IDENT))
                    # Every header contains D4 across a nibble boundary, not as a byte.
                    search.fill('D4')
                    expect(page.locator('#scan-selection-download')).to_be_disabled()
                    expect(page.locator('#scan-selection-csv')).to_be_disabled()
                    expect(page.locator('#scan-selection-zip')).to_be_disabled()
                    expect(page.locator('.scan-event')).to_have_count(0)
                    expect(search).to_have_attribute('aria-invalid', 'false')
                    for invalid in ('8D4', '8G'):
                        search.fill(invalid)
                        expect(search).to_have_attribute('aria-invalid', 'true')
                        expect(page.locator('.scan-event')).to_have_count(0)
                    search.fill('8D 40 62')
                    expect(search).to_have_attribute('aria-invalid', 'false')
                    page.locator('#scan-event-repeated').check()
                    expect(page.locator('.scan-event')).to_have_count(0)
                    timeline = page.request.get(urljoin(page.url, page.locator('#scan-timeline-download').get_attribute('href')))
                    assert timeline.ok
                    rows = list(csv.DictReader(timeline.text().splitlines()))
                    assert len(rows) == 3 and all(row['family'] == 'Mode S / ADS-B' for row in rows)
                    page.locator('#scan-event-repeated').uncheck()
                    expect(page.locator('.scan-event')).to_have_count(2)
                    with page.expect_download() as selected_download:
                        page.locator('#scan-selection-download').click()
                    selected = json.loads(Path(selected_download.value.path()).read_text())
                    assert selected['source_kind'] == 'iq_file_scan_event_selection'
                    assert selected['source_catalogue_event_count'] == 3 and selected['event_count'] == 2
                    assert selected['filters']['search_mode'] == 'hex'
                    assert {e['hex'].lower() for e in selected['events']} == {ODD.hex(), EVEN.hex()}
                    assert selected['time_reference'] == 'source_file_samples'
                    with page.expect_download() as csv_download:
                        page.locator('#scan-selection-csv').click()
                    with Path(csv_download.value.path()).open(newline='') as stream:
                        selection_rows = list(csv.DictReader(stream))
                    selected_ids = {event['id'] for event in selected['events']}
                    assert selection_rows == [row for row in rows if row['id'] in selected_ids]
                    assert len(selection_rows) == 2
                    with page.expect_download() as zip_download:
                        page.locator('#scan-selection-zip').click()
                    with zipfile.ZipFile(zip_download.value.path()) as archive:
                        packed = json.loads(archive.read('scan-selection.json'))
                        assert packed['event_count'] == 2
                        packed_rows = list(csv.DictReader(io.StringIO(archive.read('scan-selection.csv').decode())))
                        assert packed_rows == selection_rows
                        for event in packed['events']:
                            assert archive.read(event['binary_artifact']) == bytes.fromhex(event['hex'])
                        assert packed['filters'] == selected['filters']
                    assert all(row['frequency_hz'] == '' for row in selection_rows)
                    search.fill('')
                    mode.select_option('text')
                    expect(page.locator('.scan-event')).to_have_count(3)
                    response=page.request.get(urljoin(page.url,page.locator('.scan-event-binary').first.get_attribute('href')))
                    assert response.ok and response.body()==ODD
                    page.locator('#auto-scan').uncheck()
                    from test_adsb_velocity import reference_velocity_iq
                    velocity_path = Path(adsb_directory)/'velocity.cf32'
                    reference_velocity_iq().astype('<c8').tofile(velocity_path)
                    page.locator('#iq-file').set_input_files(str(velocity_path))
                    page.get_by_role('button', name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'), timeout=30000)
                    expect(page.locator('#metric-frames')).to_have_text('2')
                    expect(page.locator('.adsb-ground-speed')).to_contain_text('159.2 kt')
                    expect(page.locator('.adsb-ground-track')).to_contain_text('182.88')
                    expect(page.locator('.adsb-airspeed')).to_contain_text('TAS : 375.0 kt')
                    expect(page.locator('.adsb-heading')).to_contain_text('243.98')
                    expect(page.locator('.adsb-heading')).to_contain_text('non déterminée')
                    expect(page.locator('.adsb-vertical-rate').first).to_contain_text('-832 ft/min (GNSS)')
                    expect(page.locator('.adsb-vertical-rate').last).to_contain_text('-2304 ft/min (barométrique)')
                    expect(page.locator('.adsb-position')).to_have_count(0)
                    report_response = page.request.get(urljoin(page.url, page.locator('#download').get_attribute('href')))
                    assert report_response.ok
                    adsb_trial = next(t for t in report_response.json()['wideband_trials'] if t['decoder']=='adsb_1090es')
                    assert adsb_trial['frames'][0]['fields']['velocity']['vertical_rate_source']=='GNSS'
                    assert adsb_trial['frames'][1]['fields']['velocity']['airspeed_kind']=='TAS'
                    page.screenshot(path='browser-artifacts/adsb-velocity.png', full_page=True)
                    from test_adsb_status import reference_status_iq
                    status_path = Path(adsb_directory)/'operational.cf32'
                    reference_status_iq().astype('<c8').tofile(status_path)
                    page.locator('#iq-file').set_input_files(str(status_path))
                    page.get_by_role('button', name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'), timeout=30000)
                    expect(page.locator('#metric-frames')).to_have_text('4')
                    expect(page.locator('.adsb-operational-status')).to_contain_text('ADS-B v2')
                    expect(page.locator('.adsb-heading')).to_contain_text('Cap magnétique diffusé : 243.98')
                    expect(page.locator('.adsb-heading')).not_to_contain_text('non déterminée')
                    expect(page.locator('.adsb-position-accuracy')).to_have_count(2)
                    expect(page.locator('.adsb-position-accuracy').last).to_contain_text('< 10 m à 95 % (NACp 10)')
                    expect(page.locator('.adsb-integrity').last).to_contain_text('SIL 3 · par échantillon')
                    expect(page.locator('.adsb-velocity-accuracy')).to_contain_text('< 1 m/s à 95 % (NACv 3)')
                    expect(page.locator('.adsb-position')).to_contain_text('52.25720')
                    report_response = page.request.get(urljoin(page.url, page.locator('#download').get_attribute('href')))
                    assert report_response.ok
                    status_trial = next(t for t in report_response.json()['wideband_trials'] if t['decoder']=='adsb_1090es')
                    assert status_trial['frames'][1]['fields']['velocity']['heading_reference']=='magnetic_north'
                    assert status_trial['frames'][1]['fields']['velocity']['operational_context']['status_hex']=='8DA05F21F8000000005A3E4E0708'
                    assert status_trial['frames'][3]['fields']['position_quality']['nac_p_code']==10
                    page.screenshot(path='browser-artifacts/adsb-operational-status.png', full_page=True)
                    from test_adsb_integrity import reference_integrity_iq
                    integrity_path = Path(adsb_directory)/'integrity.cf32'
                    reference_integrity_iq().astype('<c8').tofile(integrity_path)
                    page.locator('#iq-file').set_input_files(str(integrity_path))
                    page.get_by_role('button', name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'), timeout=30000)
                    expect(page.locator('#metric-frames')).to_have_text('5')
                    expect(page.locator('.adsb-position')).to_contain_text('52.25720')
                    expect(page.locator('.adsb-pair-integrity')).to_contain_text('NIC 8 · Rc < 185.2 m')
                    expect(page.locator('.adsb-pair-integrity')).not_to_contain_text('95 %')
                    expect(page.locator('.adsb-position-accuracy').last).to_contain_text('NACp 10')
                    report_response = page.request.get(urljoin(page.url, page.locator('#download').get_attribute('href')))
                    assert report_response.ok
                    trial = next(t for t in report_response.json()['wideband_trials'] if t['decoder']=='adsb_1090es')
                    latest = trial['frames'][3]['fields']
                    assert latest['position_integrity']['nic_category']==9
                    assert latest['position_integrity_pair']['nic_category']==8
                    assert latest['position_integrity_pair']['members']['odd']['nic_category']==8
                    assert latest['position_integrity_pair']['members']['even']['nic_category']==9
                    page.screenshot(path='browser-artifacts/adsb-cpr-integrity.png', full_page=True)
                    page.locator('#file-rate').fill(previous_rate)
                # Synthetic SSB IQ: both unvalidated listening hypotheses are accessible.
                from test_ssb import fixture as ssb_fixture
                with tempfile.TemporaryDirectory() as ssb_directory:
                    ssb_path = Path(ssb_directory)/'ssb.cf32'
                    ssb_iq, ssb_rate = ssb_fixture('USB')
                    ssb_iq.astype('<c8').tofile(ssb_path)
                    previous_rate = page.locator('#file-rate').input_value()
                    page.locator('#iq-file').set_input_files(str(ssb_path))
                    page.locator('#file-rate').fill(str(ssb_rate))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=60000)
                    page.locator('#signal-list details').first.locator(':scope > summary').click()
                    expect(page.locator('.trial').filter(has_text='BLU USB')).to_have_count(1)
                    expect(page.locator('.trial').filter(has_text='BLU LSB')).to_have_count(1)
                    expect(page.locator('.ssb-tuning').first).to_contain_text('non vérifiées')
                    with page.expect_download() as downloaded:
                        page.locator('.trial').filter(has_text='BLU USB').get_by_role('link', name='Télécharger cet audio candidat').click()
                    assert Path(downloaded.value.path()).read_bytes()[:4] == b'RIFF'
                    ssb_card = page.locator('.trial').filter(has_text='BLU USB')
                    ssb_card.locator('.ssb-correction').fill('100')
                    ssb_card.get_by_role('button',name='Appliquer la correction').click()
                    expect(ssb_card).to_contain_text('Correction appliquée : 100 Hz',timeout=30000)
                    with page.expect_download() as tuned:
                        ssb_card.get_by_role('link', name='Télécharger cet audio candidat').click()
                    assert Path(tuned.value.path()).read_bytes()[:4] == b'RIFF'
                    page.locator('#file-rate').fill(previous_rate)
                # RS41 prototype: published on-air bytes on synthetic Gaussian-FSK.
                from test_rs41 import fixture as rs41_fixture,WIRE as RS41_WIRE
                with tempfile.TemporaryDirectory() as rs41_directory:
                    rs41_path=Path(rs41_directory)/'rs41.cf32';rs41_iq,rs41_rate=rs41_fixture()
                    rs41_iq.astype('<c8').tofile(rs41_path)
                    previous_rate=page.locator('#file-rate').input_value()
                    page.locator('#iq-file').set_input_files(str(rs41_path));page.locator('#file-rate').fill(str(rs41_rate))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=60000)
                    expect(page.locator('.rs41-frame')).to_have_count(1)
                    expect(page.locator('.rs41-id')).to_contain_text('K1930293')
                    expect(page.locator('.rs41-counter')).to_contain_text('5808')
                    expect(page.locator('.rs41-position')).to_contain_text('46.049344°, 16.130339°')
                    expect(page.locator('.rs41-height')).to_contain_text('32347.21 m')
                    expect(page.locator('.rs41-scope')).to_contain_text('hors couverture CRC')
                    expect(page.locator('#metric-frames')).to_have_text('1')
                    with page.expect_download() as downloaded:
                        page.locator('.rs41-download-wire_artifact').click()
                    assert Path(downloaded.value.path()).read_bytes()==RS41_WIRE
                    page.locator('#auto-scan').check();page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Parcours terminé'),timeout=60000)
                    page.locator('#scan-event-family').select_option('RS41')
                    expect(page.locator('.scan-event')).to_have_count(1)
                    expect(page.locator('.scan-event')).to_contain_text('K1930293')
                    response=page.request.get(urljoin(page.url,page.locator('.scan-event-binary').get_attribute('href')))
                    assert response.ok and response.body()==RS41_WIRE
                    page.locator('#auto-scan').uncheck();page.locator('#file-rate').fill(previous_rate)
                if os.environ.get('IQSCOPE_TEST_RS41_RADIO')=='1':
                    previous_seconds=page.locator('#seconds').input_value()
                    previous_rate=page.locator('#file-rate').input_value()
                    page.locator('#iq-file').set_input_files('corpus-cache/rs41/source.sigmf-data')
                    page.locator('#meta-file').set_input_files('corpus-cache/rs41/source.sigmf-meta')
                    page.locator('#seconds').fill('10')
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=60000)
                    expect(page.locator('.rs41-frame')).to_have_count(9)
                    expect(page.locator('.rs41-frame .rs41-id').first).to_contain_text('S1720982')
                    expect(page.locator('.rs41-frame .rs41-counter').first).to_contain_text('3403')
                    expect(page.locator('.rs41-frame .rs41-position').first).to_contain_text('50.793500°, 0.894987°')
                    expect(page.locator('#metric-frames')).to_have_text('9')
                    report=page.request.get(urljoin(page.url,page.locator('#download').get_attribute('href'))).json()
                    original_trial=next(t for t in report['wideband_trials'] if t['decoder']=='rs41_gfsk')
                    for index,link in enumerate(page.locator('.rs41-download-wire_artifact').all()):
                        response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                        assert response.ok and response.body()==bytes.fromhex(original_trial['frames'][index]['hex'])
                    page.screenshot(path='browser-artifacts/rs41-original-iq.png',full_page=True)
                    page.locator('#meta-file').set_input_files([])
                    page.locator('#seconds').fill(previous_seconds);page.locator('#file-rate').fill(previous_rate)
                # SITOR/NAVTEX: text, explicit framing, non-CRC status and received words.
                from test_sitor import fixture as sitor_fixture,TEXT as SITOR_TEXT
                with tempfile.TemporaryDirectory() as sitor_directory:
                    sitor_path=Path(sitor_directory)/'sitor.cf32';sitor_iq,sitor_rate,_=sitor_fixture()
                    sitor_iq.astype('<c8').tofile(sitor_path)
                    previous_rate=page.locator('#file-rate').input_value();previous_seconds=page.locator('#seconds').input_value()
                    page.locator('#iq-file').set_input_files(str(sitor_path));page.locator('#file-rate').fill(str(sitor_rate))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=60000)
                    expect(page.locator('.navtex-header').first).to_contain_text('QA00')
                    expect(page.locator('.navtex-completeness').first).to_contain_text('ZCZC et NNNN reçus')
                    expect(page.locator('.navtex-body').first).to_contain_text('TEST 123')
                    expect(page.locator('.sitor-validation')).to_contain_text('Aucun CRC')
                    expect(page.locator('#metric-frames')).to_have_text('0')
                    with page.expect_download() as downloaded:
                        page.locator('.navtex-download').first.click()
                    assert Path(downloaded.value.path()).read_bytes()==SITOR_TEXT.encode()
                    response=page.request.get(urljoin(page.url,page.locator('.sitor-download').get_attribute('href')))
                    assert response.ok;sitor_trial=response.json()
                    response=page.request.get(urljoin(page.url,page.locator('.sitor-symbols-download').first.get_attribute('href')))
                    assert response.ok and response.body()==bytes(s['code'] for s in sitor_trial['candidates'][0]['received_symbols'])
                    if os.environ.get('IQSCOPE_TEST_NAVTEX_RADIO')=='1':
                        page.locator('#iq-file').set_input_files('corpus-cache/navtex/source.sigmf-data')
                        page.locator('#file-rate').fill('1953');page.locator('#seconds').fill('40')
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=60000)
                        expect(page.locator('.navtex-header')).to_have_count(1)
                        expect(page.locator('.navtex-header')).to_contain_text('EA39')
                        expect(page.locator('.navtex-body')).to_contain_text('NASH POINT LIGHT, NORMAL CONDITIONS RESTORED.')
                        expect(page.locator('.navtex-completeness')).to_contain_text('sans lacune détectée')
                        expect(page.locator('#metric-frames')).to_have_text('0')
                        response=page.request.get(urljoin(page.url,page.locator('.sitor-download').get_attribute('href')))
                        assert response.ok
                        reference=json.loads(Path('corpus/navtex-reference.json').read_text())
                        assert [m['text'] for m in response.json()['messages']]==reference['expected_messages']
                        page.screenshot(path='browser-artifacts/navtex-original-iq.png',full_page=True)
                    page.locator('#file-rate').fill(previous_rate);page.locator('#seconds').fill(previous_seconds)
                # RDS: independently generated FM/DBPSK, text, CRC count, bytes and catalogue.
                from test_rds import fixture as rds_fixture,packet as rds_packet
                with tempfile.TemporaryDirectory() as rds_directory:
                    rds_path=Path(rds_directory)/'rds.cf32';rds_iq,rds_rate,rds_words=rds_fixture()
                    rds_iq.astype('<c8').tofile(rds_path)
                    previous_rate=page.locator('#file-rate').input_value()
                    page.locator('#iq-file').set_input_files(str(rds_path));page.locator('#file-rate').fill(str(rds_rate))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=60000)
                    expect(page.locator('.rds-station')).to_have_count(1)
                    expect(page.locator('.rds-identity')).to_contain_text('6204')
                    expect(page.locator('.rds-ps')).to_have_text('YLE X3M ')
                    expect(page.locator('.rds-radiotext')).to_have_text('HELLO RDS')
                    expect(page.locator('.rds-rt-status')).to_have_text('RadioText complet')
                    response=page.request.get(urljoin(page.url,page.locator('.rds-download').get_attribute('href')))
                    assert response.ok;rds_trial=response.json()
                    expect(page.locator('#metric-frames')).to_have_text(str(len(rds_trial['frames'])))
                    page.get_by_text('Groupes RDS reçus et octets',exact=True).click()
                    with page.expect_download() as downloaded:
                        page.locator('.rds-download-wire_artifact').first.click()
                    received=Path(downloaded.value.path()).read_bytes()
                    assert received==bytes.fromhex(rds_trial['frames'][0]['hex']) and received in [rds_packet(g) for g in rds_words]
                    page.locator('#auto-scan').check();page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Parcours terminé'),timeout=60000)
                    page.locator('#scan-event-family').select_option('RDS')
                    expect(page.locator('.scan-event')).to_have_count(len(rds_trial['frames']))
                    expect(page.locator('.scan-event').first).to_contain_text('6204')
                    response=page.request.get(urljoin(page.url,page.locator('.scan-event-binary').first.get_attribute('href')))
                    assert response.ok and response.body()==received
                    page.locator('#auto-scan').uncheck()
                    if os.environ.get('IQSCOPE_TEST_RDS_RADIO')=='1':
                        page.locator('#iq-file').set_input_files('corpus-cache/rds/source.sigmf-data')
                        page.locator('#file-rate').fill('4000000')
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=90000)
                        expect(page.locator('.rds-station')).to_have_count(2)
                        expect(page.locator('.rds-ps').first).to_contain_text('LBC')
                        expect(page.locator('.rds-ps').last).to_contain_text('Radio 1')
                        expect(page.locator('.rds-rt-status').first).to_contain_text('incomplet')
                        expect(page.locator('.rds-rt-status').last).to_contain_text('incomplet')
                        response=page.request.get(urljoin(page.url,page.locator('.rds-download').get_attribute('href')))
                        assert response.ok and len(response.json()['frames'])==40
                        page.screenshot(path='browser-artifacts/rds-original-iq.png',full_page=True)
                    page.locator('#file-rate').fill(previous_rate)
                # APT images: automatic IQ import, browser image loading and numeric exports.
                from test_apt import fixture as apt_fixture,png_pixels
                with tempfile.TemporaryDirectory() as apt_directory:
                    apt_path=Path(apt_directory)/'apt.cf32';apt_iq,apt_rate,_=apt_fixture(lines=7)
                    apt_iq.astype('<c8').tofile(apt_path)
                    previous_rate=page.locator('#file-rate').input_value()
                    page.locator('#iq-file').set_input_files(str(apt_path));page.locator('#file-rate').fill(str(apt_rate))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=60000)
                    expect(page.locator('.apt-image')).to_have_count(1)
                    expect(page.locator('.apt-scope')).to_contain_text('Aucun CRC')
                    expect(page.locator('#metric-frames')).to_have_text('0')
                    expect(page.locator('.apt-preview')).to_have_count(2)
                    page.wait_for_function("Array.from(document.querySelectorAll('.apt-preview')).every(i=>i.complete && i.naturalWidth===909 && i.naturalHeight>=3)")
                    response=page.request.get(urljoin(page.url,page.locator('.apt-download').get_attribute('href')))
                    assert response.ok
                    image=response.json()['images'][0]
                    response=page.request.get(urljoin(page.url,page.locator('.apt-download-full').get_attribute('href')))
                    assert response.ok and png_pixels(response.body()).shape==(image['height'],2080)
                    with page.expect_download() as downloaded:
                        page.get_by_role('link',name='Pixels uint8 binaires',exact=True).click()
                    assert Path(downloaded.value.path()).read_bytes()==bytes.fromhex(image['pixels_u8_hex'])
                    page.screenshot(path='browser-artifacts/apt-synthetic-iq.png',full_page=True)
                    if os.environ.get('IQSCOPE_TEST_APT_RADIO')=='1':
                        page.locator('#iq-file').set_input_files('corpus-cache/apt/source.sigmf-data')
                        page.locator('#file-rate').fill('62500')
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=60000)
                        expect(page.locator('.apt-image')).to_have_count(1)
                        page.wait_for_function("Array.from(document.querySelectorAll('.apt-preview')).every(i=>i.complete && i.naturalWidth===909 && i.naturalHeight>=3)")
                        response=page.request.get(urljoin(page.url,page.locator('.apt-download').get_attribute('href')))
                        assert response.ok and response.json()['images'][0]['height']>=10
                        page.screenshot(path='browser-artifacts/apt-original-iq.png',full_page=True)
                    page.locator('#file-rate').fill(previous_rate)
                # AIS GMSK: published fields on independent synthetic IQ, then original RF IQ.
                from test_ais import fixture as ais_fixture,PACKET as AIS_PACKET
                with tempfile.TemporaryDirectory() as ais_directory:
                    ais_path=Path(ais_directory)/'ais.cf32';ais_iq,ais_rate=ais_fixture()
                    ais_iq.astype('<c8').tofile(ais_path)
                    previous_rate=page.locator('#file-rate').input_value()
                    page.locator('#iq-file').set_input_files(str(ais_path));page.locator('#file-rate').fill(str(ais_rate))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                    expect(page.locator('.ais-message')).to_have_count(1)
                    expect(page.locator('.ais-message .ais-identity')).to_contain_text('477553000')
                    expect(page.locator('.ais-message .ais-position')).to_contain_text('47.582833°, -122.345833°')
                    with page.expect_download() as downloaded:
                        page.get_by_role('link',name='Télécharger la trame AIS avec FCS',exact=True).click()
                    assert Path(downloaded.value.path()).read_bytes()==AIS_PACKET
                    page.locator('#auto-scan').check()
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Parcours terminé'),timeout=30000)
                    page.locator('#scan-event-family').select_option('AIS')
                    expect(page.locator('.scan-event')).to_have_count(1)
                    expect(page.locator('.scan-event')).to_contain_text('477553000')
                    response=page.request.get(urljoin(page.url,page.locator('.scan-event-binary').get_attribute('href')))
                    assert response.ok and response.body()==AIS_PACKET
                    page.locator('#auto-scan').uncheck()
                    if os.environ.get('IQSCOPE_TEST_AIS_RADIO')=='1':
                        page.locator('#iq-file').set_input_files('corpus-cache/ais/source-prefix.sdriq')
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=60000)
                        expect(page.locator('.ais-message').first.locator('.ais-identity')).to_contain_text('235093883')
                        expect(page.locator('.ais-message').first.locator('.ais-position')).to_contain_text('51.458805°, 0.278397°')
                        response=page.request.get(urljoin(page.url,page.locator('.ais-download').get_attribute('href')))
                        assert response.ok
                        ais_trial=response.json()
                        assert sum(f['channel']['ais_channel']=='A' for f in ais_trial['frames'])==43
                        assert sum(f['channel']['ais_channel']=='B' for f in ais_trial['frames'])==38
                        assert ais_trial['source_window_reference']['start_sample']==0
                        page.screenshot(path='browser-artifacts/ais-original-iq.png',full_page=True)
                    page.locator('#iq-file').set_input_files(str(ais_path));page.locator('#file-rate').fill(previous_rate)
                # Independent POCSAG FSK IQ: actual import, safe text and JSON export.
                from test_pocsag import reference_pocsag_iq, TEXT as POCSAG_TEXT
                with tempfile.TemporaryDirectory() as pager_directory:
                    pager_path = Path(pager_directory)/'pager.cf32'
                    reference_pocsag_iq().astype('<c8').tofile(pager_path)
                    previous_rate = page.locator('#file-rate').input_value()
                    page.locator('#iq-file').set_input_files(str(pager_path))
                    page.locator('#file-rate').fill('24000')
                    page.get_by_role('button', name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'), timeout=30000)
                    expect(page.locator('.pocsag-message')).to_have_count(1)
                    expect(page.locator('.pocsag-address')).to_contain_text('1200 · adresse 1234567')
                    expect(page.locator('.pocsag-text')).to_have_text(POCSAG_TEXT)
                    expect(page.locator('.pocsag-message b')).to_have_count(0)
                    expect(page.locator('.pocsag-validation')).to_contain_text('Aucun CRC')
                    expect(page.locator('#metric-frames')).to_have_text('0')
                    with page.expect_download() as event:
                        page.get_by_role('link', name='Télécharger les messages POCSAG (JSON)').click()
                    pager_report = json.loads(Path(event.value.path()).read_text())
                    pager_message = pager_report['messages'][0]
                    assert pager_message['fields']['text']==POCSAG_TEXT
                    assert pager_message['fields']['function']==3
                    assert pager_message['bch_valid'] and pager_message['even_parity_valid']
                    assert len(pager_message['batch_sync_bit_starts'])==2
                    page.screenshot(path='browser-artifacts/pocsag.png', full_page=True)
                    reference_pocsag_iq(text='00123 45-67', function=0).astype('<c8').tofile(pager_path)
                    page.locator('#iq-file').set_input_files(str(pager_path))
                    page.get_by_role('button', name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'), timeout=30000)
                    expect(page.locator('.pocsag-format')).to_contain_text('Message numérique')
                    expect(page.locator('.pocsag-text')).to_contain_text('00123 45-67')
                    # A checked BCH repair must be visible and preserve received words.
                    from test_pocsag import transmission, message_words
                    damaged_words = message_words()
                    damaged_words[15] ^= (1 << 15) | (1 << 11)
                    reference_pocsag_iq(bits_override=transmission(damaged_words)).astype('<c8').tofile(pager_path)
                    page.locator('#iq-file').set_input_files(str(pager_path))
                    page.get_by_role('button', name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'), timeout=30000)
                    expect(page.locator('.pocsag-text')).to_have_text(POCSAG_TEXT)
                    expect(page.locator('.pocsag-corrections')).to_contain_text('2 bits')
                    expect(page.locator('#metric-frames')).to_have_text('0')
                    response = page.request.get(urljoin(page.url, page.locator('#download').get_attribute('href')))
                    assert response.ok
                    repaired = next(t for t in response.json()['wideband_trials'] if t['decoder']=='pocsag')['messages'][0]
                    assert repaired['corrected_bits']==2
                    assert repaired['validation_stage']=='after_BCH_correction'
                    assert not repaired['received_bch_parity_valid']
                    assert repaired['codewords_hex'][1]!=repaired['decoded_codewords_hex'][1]
                    assert repaired['corrections'][0]['role']=='message'
                    page.screenshot(path='browser-artifacts/pocsag-bch.png', full_page=True)
                    if os.environ.get('IQSCOPE_TEST_POCSAG_RADIO')=='1':
                        PUBLISHED_TEXT = 'This is a test of the pager. It should span a couple frames.'
                        page.locator('#input-kind').select_option('audio')
                        page.locator('#iq-file').set_input_files('corpus-cache/pocsag-radio/lab/pager_addr0.wav')
                        page.get_by_role('button', name='Analyser automatiquement').click()
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'), timeout=30000)
                        expect(page.locator('.pocsag-message')).to_have_count(1)
                        expect(page.locator('.pocsag-address')).to_contain_text('adresse 1100000')
                        expect(page.locator('.pocsag-text')).to_have_text(PUBLISHED_TEXT)
                        expect(page.locator('.pocsag-audio-reference')).to_contain_text('aucun centre RF')
                        expect(page.locator('#metric-frames')).to_have_text('0')
                        response = page.request.get(urljoin(page.url, page.locator('#download').get_attribute('href')))
                        assert response.ok
                        recording_report = response.json()
                        assert recording_report['source_kind']=='receiver_audio'
                        assert recording_report['center_frequency_hz'] is None
                        recording_trial = next(t for t in recording_report['wideband_trials'] if t['decoder']=='pocsag')
                        assert recording_trial['messages'][0]['fields']['text']==PUBLISHED_TEXT
                        assert recording_trial['messages'][0]['channel'] is None
                        assert recording_trial['messages'][0]['corrected_bits']==0
                        with page.expect_download() as event:
                            page.get_by_role('link', name='Télécharger les messages POCSAG (JSON)').click()
                        assert json.loads(Path(event.value.path()).read_text())==recording_trial
                        page.screenshot(path='browser-artifacts/pocsag-radio.png', full_page=True)
                        page.locator('#input-kind').select_option('iq')
                        page.locator('#iq-file').set_input_files(str(pager_path))
                    page.locator('#file-rate').fill(previous_rate)
                with tempfile.TemporaryDirectory() as directory:
                    from iqscope import demo
                    meta = demo(directory)
                    page.locator('#iq-file').set_input_files(str(meta.with_suffix('.sigmf-data')))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator("#status-text")).to_have_text(re.compile("^Analyse terminée"), timeout=30000)
                    assert page.locator('#metric-signals').inner_text() == '2'
                reference=Path('corpus-cache/rtl433-reference/gfile001.cu8')
                if os.environ.get('IQSCOPE_TEST_RTL433')=='1':
                    import numpy as np
                    for capture,expected_model,temperature,humidity in [(reference,'Fineoffset-WH2',24.6,33),(reference.with_name('wh25.cu8'),'Fineoffset-WH25',23.2,57)]:
                        raw=np.fromfile(capture,dtype='u1').astype(np.float32)
                        x=((raw[::2]-127.5)+1j*(raw[1::2]-127.5))/127.5
                        with tempfile.TemporaryDirectory() as directory:
                            data=Path(directory)/'sensor.sigmf-data'
                            meta=data.with_suffix('.sigmf-meta')
                            x.astype('<c8').tofile(data)
                            meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':250000}}))
                            page.locator('#iq-file').set_input_files(str(data))
                            page.locator('#meta-file').set_input_files(str(meta))
                            page.get_by_role('button',name='Analyser automatiquement').click()
                            card=page.locator('.rtl433-message').first
                            expect(card).to_contain_text(expected_model,timeout=30000)
                            expect(card).to_contain_text(str(temperature))
                            expect(card).to_contain_text(str(humidity))
                            if expected_model=='Fineoffset-WH25':
                                expect(card).to_contain_text('1001.1')
                            expect(card).to_contain_text('Non revérifiée par IQScope')
                            with page.expect_download() as event:
                                page.get_by_role('link',name='Télécharger les valeurs des capteurs (JSON)').click()
                            downloaded=json.loads(Path(event.value.path()).read_text())
                            assert downloaded['messages'][0]['fields']['temperature_C']==temperature
                            assert downloaded['messages'][0]['fields']['humidity']==humidity
                            if expected_model=='Fineoffset-WH25':
                                assert downloaded['messages'][0]['fields']['pressure_hPa']==1001.1
                            assert downloaded['messages'][0]['independently_validated'] is False
                # PSK uses synthetic references: no claim of real-radio validation.
                from test_psk import fixture as psk_fixture, equivalent as psk_equivalent
                from test_psk_rrc import fixture as psk_rrc_fixture
                for order,shape in [(2,'rectangular_trial'),(4,'rectangular_trial'),(8,'rectangular_trial'),(2,'rrc_trial'),(4,'rrc_trial')]:
                    import numpy as np
                    if shape=='rrc_trial':
                        x,fs,expected,_=psk_rrc_fixture(order,clock_ppm=175)
                    else:
                        x,fs,expected=psk_fixture(order)
                    with tempfile.TemporaryDirectory() as directory:
                        data=Path(directory)/'psk.sigmf-data'
                        meta=data.with_suffix('.sigmf-meta')
                        x.astype('<c8').tofile(data)
                        meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                        page.locator('#iq-file').set_input_files(str(data))
                        page.locator('#meta-file').set_input_files(str(meta))
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        card=page.locator('.psk-candidate').first
                        modulation={2:'BPSK',4:'QPSK',8:'8-PSK'}[order]
                        expect(card).to_contain_text(f'{modulation} · symboles candidats, sans CRC',timeout=30000)
                        expect(card).to_contain_text('Protocole non identifié')
                        expect(card.locator('canvas')).to_be_visible()
                        expect(card.locator('.psk-pulse-shape')).to_contain_text('RRC' if shape=='rrc_trial' else 'rectangulaires')
                        expect(card.locator('.psk-bits')).to_have_text(re.compile('^[01]+$'))
                        with page.expect_download() as event:
                            page.get_by_role('link',name='Télécharger le rapport PSK',exact=True).click()
                        decoded=json.loads(Path(event.value.path()).read_text())['candidates'][0]
                        assert psk_equivalent(decoded['symbols'],expected,order)
                        assert decoded['evidence']['checksum']=='not_checked'
                        assert decoded['parameters']['pulse_shape']==shape
                        assert page.locator('#metric-frames').inner_text()=='0'
                from test_qam import fixture as qam_fixture, equivalent as qam_equivalent
                x,fs,expected,_=qam_fixture(clock_ppm=175)
                with tempfile.TemporaryDirectory() as directory:
                    data=Path(directory)/'qam.sigmf-data';meta=data.with_suffix('.sigmf-meta')
                    x.astype('<c8').tofile(data)
                    meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                    page.locator('#iq-file').set_input_files(str(data))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    card=page.locator('.qam16-candidate').first
                    expect(card).to_contain_text('16-QAM · symboles candidats, sans CRC',timeout=30000)
                    expect(card).to_contain_text('Protocole non identifié')
                    expect(card.locator('canvas')).to_be_visible()
                    expect(card.locator('.qam16-bits')).to_have_text(re.compile('^[01]+$'))
                    with page.expect_download() as event:
                        page.get_by_role('link',name='Télécharger le rapport 16-QAM',exact=True).click()
                    decoded=json.loads(Path(event.value.path()).read_text())['candidates'][0]
                    assert qam_equivalent(decoded['symbols'],expected)
                    assert decoded['evidence']['checksum']=='not_checked'
                    with page.expect_download() as event:
                        page.get_by_role('link',name='Télécharger 16-QAM · fiabilité des bits',exact=True).click()
                    soft=json.loads(Path(event.value.path()).read_text())
                    assert soft==decoded['soft_bits']
                    assert len(soft['llr'])==decoded['bit_count']
                    assert soft['status']=='likelihood_model_estimated'
                    assert page.locator('#metric-frames').inner_text()=='0'
                Path('browser-artifacts').mkdir(exist_ok=True)
                page.screenshot(path='browser-artifacts/desktop.png', full_page=True)
                # Exercise actual candidate text display through the same import UI.
                with tempfile.TemporaryDirectory() as directory:
                    from test_rtty import fixture, TEXT
                    import numpy as np
                    x,fs = fixture()
                    raw = Path(directory)/'rtty.sigmf-data'
                    meta = Path(directory)/'rtty.sigmf-meta'
                    x.astype('<c8').tofile(raw)
                    meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                    page.locator('#iq-file').set_input_files(str(raw))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.rtty-text').first).to_have_text(TEXT,timeout=30000)
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                with tempfile.TemporaryDirectory() as directory:
                    from test_cw import fixture as cw_fixture, TEXT as CW_TEXT
                    x,fs = cw_fixture()
                    raw = Path(directory)/'cw.sigmf-data'
                    meta = Path(directory)/'cw.sigmf-meta'
                    x.astype('<c8').tofile(raw)
                    meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                    page.locator('#iq-file').set_input_files(str(raw))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.cw-text').first).to_have_text(CW_TEXT,timeout=30000)
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                with tempfile.TemporaryDirectory() as directory:
                    from test_fsk import fixture as fsk_fixture
                    x,fs,expected = fsk_fixture(fs=192000)
                    x *= np.exp(2j*np.pi*35000*np.arange(len(x))/fs)
                    raw = Path(directory)/'fsk.sigmf-data'
                    meta = Path(directory)/'fsk.sigmf-meta'
                    x.astype('<c8').tofile(raw)
                    meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                    page.locator('#iq-file').set_input_files(str(raw))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.fsk-bits').first).to_be_visible(timeout=30000)
                    expect(page.locator('.system-candidate-item').filter(has_text='2-FSK')).to_have_count(1)
                    expect(page.locator('.system-summary')).to_contain_text('sans identification confirmée du protocole')
                    assert page.locator('.fsk-bits').first.inner_text() in expected
                    expect(page.locator('.fsk-frequency').first).to_have_text(re.compile('0.0353[0-9]+ MHz'))
                    binary_link = page.get_by_role('link',name='Télécharger le binaire compacté')
                    response = page.request.get(urljoin(page.url,binary_link.get_attribute('href')))
                    assert response.ok and len(response.body())>0
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                with tempfile.TemporaryDirectory() as directory:
                    from test_fsk4 import fixture as fsk4_fixture
                    x,fs,expected = fsk4_fixture(fs=192000)
                    x *= np.exp(-2j*np.pi*35000*np.arange(len(x))/fs)
                    raw = Path(directory)/'fsk4.sigmf-data'
                    meta = Path(directory)/'fsk4.sigmf-meta'
                    x.astype('<c8').tofile(raw)
                    meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                    page.locator('#iq-file').set_input_files(str(raw))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.fsk4-symbols').first).to_be_visible(timeout=30000)
                    assert page.locator('.fsk4-symbols').first.inner_text() in expected
                    symbol_link = page.get_by_role('link',name='Télécharger les symboles 4-FSK')
                    response = page.request.get(urljoin(page.url,symbol_link.get_attribute('href')))
                    assert response.ok and response.body().decode('ascii') in expected
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                with tempfile.TemporaryDirectory() as directory:
                    from test_ax25 import fixture as ax25_fixture, TEXT as AX25_TEXT
                    x,fs = ax25_fixture()
                    raw = Path(directory)/'ax25.sigmf-data'
                    meta = Path(directory)/'ax25.sigmf-meta'
                    x.astype('<c8').tofile(raw)
                    meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                    page.locator('#iq-file').set_input_files(str(raw))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.ax25-text').first).to_have_text(AX25_TEXT,timeout=30000)
                    expect(page.locator('.ax25-addresses').first).to_contain_text('N0CALL-1 → APRS')
                    assert int(page.locator('#metric-frames').inner_text())>=3
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                with tempfile.TemporaryDirectory() as directory:
                    from test_ofdm import fixture as ofdm_fixture
                    x,fs = ofdm_fixture()
                    raw = Path(directory)/'ofdm.sigmf-data'
                    meta = Path(directory)/'ofdm.sigmf-meta'
                    x.astype('<c8').tofile(raw)
                    meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                    page.locator('#iq-file').set_input_files(str(raw))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.ofdm-parameters').first).to_have_text('64 échantillons utiles · garde 16 · période 80',timeout=30000)
                    assert page.locator('#metric-frames').inner_text()=='0'
                    link = page.get_by_role('link',name='Télécharger les indices de préfixe cyclique')
                    response = page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok and response.json()['candidates']
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                with tempfile.TemporaryDirectory() as directory:
                    from test_lora import synchronized_preamble
                    from test_lora_payload import RATE_VECTORS
                    x,fs = synchronized_preamble(offset=0,cfo_bins=0,data_symbols=RATE_VECTORS['8-4-1-bit-errors'])
                    import numpy as np
                    x = np.r_[np.zeros(int(1.1*fs),dtype=complex),x]
                    raw = Path(directory)/'lora.sigmf-data'
                    meta = Path(directory)/'lora.sigmf-meta'
                    x.astype('<c8').tofile(raw)
                    meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                    page.locator('#iq-file').set_input_files(str(raw))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.lora-candidate').first).to_contain_text('SF8',timeout=30000)
                    assert page.locator('#metric-frames').inner_text()=='1'
                    link = page.get_by_role('link',name='Télécharger le rapport LoRa')
                    response = page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok and response.json()['candidates']
                    assert len(response.json()['frames'])==1
                    assert response.json()['frames'][0]['time_seconds']>1
                    assert response.json()['temporal_search']['window_count']>1
                    expect(page.locator('.lora-search-coverage')).to_contain_text('Recherche LoRa partielle')
                    expect(page.locator('.lora-sync-evidence').first).to_contain_text('Paire de chirps opposés candidate')
                    expect(page.locator('.lora-sync-word').first).to_contain_text('0x34')
                    expect(page.locator('.lora-header').first).to_contain_text('5 octets annoncés')
                    expect(page.locator('.lora-header').first).to_contain_text('codage 4/8')
                    expect(page.locator('.lora-fec-corrections').first).to_contain_text('1 bit de codeword corrigé')
                    expect(page.locator('.lora-data-symbols').first).to_contain_text('24 symboles CSS bruts candidats')
                    assert any(c.get('sync_word',{}).get('value_hex')=='34' for c in response.json()['candidates'])
                    assert any(c.get('data_symbols',{}).get('symbol_bins')==RATE_VECTORS['8-4-1-bit-errors'] for c in response.json()['candidates'])
                    expect(page.locator('.lora-payload-text').first).to_have_text('HELLO')
                    binary=page.get_by_role('link',name='Télécharger la charge utile LoRa')
                    response=page.request.get(urljoin(page.url,binary.get_attribute('href')))
                    assert response.ok and response.body()==b'HELLO'
                    page.locator('#auto-scan').check()
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Parcours terminé'),timeout=30000)
                    expect(page.locator('.scan-event')).to_have_count(1)
                    page.locator('#scan-event-family').select_option('LoRa PHY')
                    expect(page.locator('.scan-event')).to_contain_text('Charge utile PHY sans CRC')
                    response=page.request.get(urljoin(page.url,page.locator('.scan-event-binary').get_attribute('href')))
                    assert response.ok and response.body()==b'HELLO'
                    page.locator('#auto-scan').uncheck()
                with tempfile.TemporaryDirectory() as directory:
                    expect(page.locator('#experimental-lora')).not_to_be_checked()
                    page.locator('#experimental-lora').check()
                    from test_lora_matched import fixture as inferred_fixture
                    x,fs=inferred_fixture(missing=True)
                    raw=Path(directory)/'inferred.sigmf-data'
                    meta=Path(directory)/'inferred.sigmf-meta'
                    x.astype('<c8').tofile(raw)
                    meta.write_text(json.dumps({'global':{'core:datatype':'cf32_le','core:sample_rate':fs}}))
                    page.locator('#iq-file').set_input_files(str(raw))
                    page.locator('#meta-file').set_input_files(str(meta))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.lora-experimental-mode')).to_contain_text('LoRa expérimental activé',timeout=30000)
                    expect(page.locator('.lora-inferred-boundary')).to_contain_text('quart de chirp non confirmé',timeout=30000)
                    expect(page.locator('.lora-payload-text')).to_have_text('HELLO')
                    link=page.get_by_role('link',name='Télécharger le rapport LoRa')
                    response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok and response.json()['frames'][0]['quarter_chirp_validated'] is False
                    assert response.json()['mode']=='experimental_guarded'
                    assert response.json()['frames'][0]['experimental_mode'] is True
                    payload=page.get_by_role('link',name='Télécharger la charge utile LoRa')
                    binary=page.request.get(urljoin(page.url,payload.get_attribute('href')))
                    assert binary.ok and binary.body()==b'HELLO'
                    page.locator('#experimental-lora').uncheck()
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                if os.environ.get('IQSCOPE_TEST_AX25_IQ')=='1':
                    reference=json.loads(Path('corpus-cache/aprs-iq/summary.json').read_text())
                    previous_seconds=page.locator('#seconds').input_value()
                    page.locator('#input-kind').select_option('iq')
                    page.locator('#seconds').fill('20')
                    page.locator('#meta-file').set_input_files([])
                    page.locator('#iq-file').set_input_files('corpus-cache/aprs-iq/recording.wav')
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                    expect(page.locator('#metric-frames')).to_have_text('5')
                    expect(page.locator('#center-label')).to_have_text('Fréquences relatives à la capture')
                    expect(page.locator('.fm-ax25-integrity')).to_have_count(5)
                    expect(page.locator('.ax25-link-type')).to_have_count(5)
                    expect(page.locator('.ax25-link-type').filter(has_text='AX.25 RR')).to_have_count(2)
                    expect(page.locator('.ax25-control-candidate')).to_have_count(6)
                    expect(page.locator('.ax25-link-text-candidate')).to_have_count(3)
                    expect(page.locator('.ax25-link-text-candidate').first).to_contain_text('K2YYD-10 DE N2RQ-9')
                    expect(page.locator('.ax25-text')).to_have_count(0)
                    expect(page.locator('.aprs-position')).to_have_count(0)
                    page.locator('#signal-list details').first.locator(':scope > summary').click()
                    expect(page.locator('.fm-ax25-signal')).to_be_visible()
                    response=page.request.get(urljoin(page.url,page.locator('#download').get_attribute('href')))
                    assert response.ok
                    rf_report=response.json()
                    assert rf_report['sample_rate']==39062 and rf_report['center_frequency_hz']==0
                    rf_trial=next(t for t in rf_report['wideband_trials'] if t['decoder']=='afsk1200_fm_ax25')
                    assert [f['hex'] for f in rf_trial['frames']]==reference['frame_hex']
                    assert all(f['fcs_valid'] and f['fields']['pid'] is None and not f['fields']['payload_hex']
                               and not f['channel']['rf_center_known'] for f in rf_trial['frames'])
                    response=page.request.get(urljoin(page.url,page.locator('.fm-ax25-download').get_attribute('href')))
                    assert response.ok and response.json()==rf_trial
                    expect(page.locator('.ax25-wire-download')).to_have_count(5)
                    response=page.request.get(urljoin(page.url,page.locator('.ax25-wire-download').first.get_attribute('href')))
                    assert response.ok and response.body()==bytes.fromhex(reference['frame_hex'][0])
                    expect(page.locator('.ax25-kiss-download')).to_have_count(1)
                    expect(page.locator('.ax25-kiss-scope')).to_contain_text('sans FCS ni horodatage')
                    response=page.request.get(urljoin(page.url,page.locator('.ax25-kiss-download').get_attribute('href')))
                    # None of this recording's five bodies requires KISS escaping.
                    expected_kiss=b''.join(b'\xc0\x00'+bytes.fromhex(h)[:-2]+b'\xc0' for h in reference['frame_hex'])
                    assert response.ok and response.body()==expected_kiss
                    assert rf_trial['kiss_export']['frame_count']==5 and rf_trial['kiss_export']['fcs_included'] is False
                    page.screenshot(path='browser-artifacts/fm-ax25-iq.png',full_page=True)
                    page.locator('#seconds').fill('10')
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#metric-frames')).to_have_text('3',timeout=30000)
                    expect(page.locator('#file-previous')).to_be_disabled()
                    expect(page.locator('#file-next')).to_be_enabled()
                    page.get_by_role('button',name='Fenêtre suivante',exact=True).click()
                    expect(page.locator('#metric-frames')).to_have_text('2',timeout=30000)
                    expect(page.locator('#file-window-info')).to_contain_text('[390620, 734328)')
                    expect(page.locator('#file-start')).to_have_value('10')
                    expect(page.locator('#file-next')).to_be_disabled()
                    expect(page.locator('#file-previous')).to_be_enabled()
                    response=page.request.get(urljoin(page.url,page.locator('#download').get_attribute('href')))
                    tail_report=response.json()
                    assert tail_report['source_sample_start']==390620 and tail_report['source_sample_end']==734328
                    tail=next(t for t in tail_report['wideband_trials'] if t['decoder']=='afsk1200_fm_ax25')
                    assert [f['hex'] for f in tail['frames']]==reference['frame_hex'][3:]
                    response=page.request.get(urljoin(page.url,page.locator('.fm-ax25-download').get_attribute('href')))
                    assert response.ok and response.json()==tail and tail['source_window_reference']['start_sample']==390620
                    page.get_by_role('button',name='Fenêtre précédente',exact=True).click()
                    expect(page.locator('#metric-frames')).to_have_text('3',timeout=30000)
                    expect(page.locator('#file-start')).to_have_value('0')
                    expect(page.locator('#file-previous')).to_be_disabled()
                    page.screenshot(path='browser-artifacts/iq-file-windows.png',full_page=True)
                    page.locator('#auto-scan').check()
                    page.locator('#scan-limit').fill('1')
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.scan-window-row')).to_have_count(1,timeout=60000)
                    expect(page.locator('#scan-summary')).to_contain_text('Budget de fenêtres atteint')
                    expect(page.locator('#scan-resume')).to_be_enabled(timeout=30000)
                    response=page.request.get(urljoin(page.url,page.locator('#scan-download').get_attribute('href')))
                    assert response.ok
                    scan=response.json()
                    assert scan['status']=='window_budget_exhausted' and scan['next_start_sample']==195310
                    assert scan['coverage']['end_sample']==390620
                    page.get_by_role('button',name='Reprendre le parcours',exact=True).click()
                    expect(page.locator('#file-window-info')).to_contain_text('[195310, 585930)',timeout=60000)
                    expect(page.locator('#scan-resume')).to_be_enabled(timeout=30000)
                    response=page.request.get(urljoin(page.url,page.locator('#download').get_attribute('href')))
                    scan_window=response.json()
                    assert scan_window['source_sample_start']==195310
                    selected_trial=next(t for t in scan_window['wideband_trials'] if t['decoder']=='afsk1200_fm_ax25')
                    assert set(reference['frame_hex'][3:]).issubset({f['hex'] for f in selected_trial['frames']})
                    response=page.request.get(urljoin(page.url,page.locator('.fm-ax25-download').get_attribute('href')))
                    assert response.ok and response.json()==selected_trial
                    page.screenshot(path='browser-artifacts/iq-file-scan.png',full_page=True)
                    page.locator('#file-start').fill('0')
                    page.locator('#scan-limit').fill('4')
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Parcours terminé'),timeout=60000)
                    expect(page.locator('.scan-window-row')).to_have_count(3)
                    expect(page.locator('.scan-event')).to_have_count(5)
                    expect(page.locator('#scan-event-summary')).to_contain_text('10 observation(s) retenue(s)')
                    expect(page.locator('#scan-event-summary')).to_contain_text('5 regroupement(s)')
                    page.locator('#scan-event-family').select_option('AX.25')
                    response=page.request.get(urljoin(page.url,page.locator('#scan-events-download').get_attribute('href')))
                    assert response.ok
                    catalogue=response.json()
                    assert {e['hex'] for e in catalogue['events']}==set(reference['frame_hex'])
                    assert all(e['observation_count']==2 for e in catalogue['events'])
                    page.locator('#scan-event-search').fill('n2rq-9')
                    expect(page.locator('.scan-event').first).to_contain_text('N2RQ-9')
                    matching_count = page.locator('.scan-event').count()
                    for card in page.locator('.scan-event').all():
                        expect(card).to_contain_text('N2RQ-9')
                    page.locator('#scan-event-repeated').check()
                    expect(page.locator('.scan-event')).to_have_count(matching_count)
                    page.locator('#scan-event-search').fill('')
                    page.locator('#scan-event-repeated').uncheck()
                    expect(page.locator('.scan-event')).to_have_count(5)
                    first=page.locator('.scan-event').first
                    response=page.request.get(urljoin(page.url,first.locator('.scan-event-binary').get_attribute('href')))
                    assert response.ok and response.body()==bytes.fromhex(catalogue['events'][0]['hex'])
                    first.locator('.scan-event-observations').select_option('1')
                    first.get_by_role('button',name='Consulter cette observation',exact=True).click()
                    expect(page.locator('#file-window-info')).to_contain_text('[195310, 585930)',timeout=30000)
                    expect(page.locator('#scan-resume')).to_be_disabled()
                    page.screenshot(path='browser-artifacts/iq-scan-events.png',full_page=True)
                    page.locator('#auto-scan').uncheck()
                    page.locator('#scan-limit').fill('8')
                    page.locator('#seconds').fill(previous_seconds)
                with tempfile.TemporaryDirectory() as directory:
                    from test_cw import fixture as audio_fixture, TEXT as AUDIO_TEXT
                    from scipy.io import wavfile
                    x,fs = audio_fixture()
                    wave = Path(directory)/'audio.wav'
                    mp3 = Path(directory)/'audio.mp3'
                    wavfile.write(wave,fs,x.real.astype(np.float32))
                    subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(wave),str(mp3)],check=True,timeout=20)
                    page.locator('#input-kind').select_option('audio')
                    page.locator('#seconds').fill('20')
                    page.locator('#iq-file').set_input_files(str(mp3))
                    expect(page.locator('#meta-file')).to_be_disabled()
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.cw-text').first).to_have_text(AUDIO_TEXT,timeout=30000)
                    expect(page.locator('#source-badge')).to_have_text('Audio · fréquences audio')
                    expect(page.locator('#center-label')).to_contain_text('aucune fréquence RF')
                    expect(page.locator('#audio-preview')).to_be_visible()
                    response = page.request.get(urljoin(page.url,page.locator('#audio-preview').get_attribute('src')))
                    assert response.ok and response.body()[:4]==b'RIFF'
                    assert page.locator('#metric-frames').inner_text()=='0'
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                with tempfile.TemporaryDirectory() as directory:
                    from test_tones import keypad
                    wave = Path(directory)/'keys.wav'
                    wavfile.write(wave,8000,keypad('52#').astype('float32'))
                    page.locator('#iq-file').set_input_files(str(wave))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    page.locator('.tone-keys').wait_for(state='attached',timeout=30000)
                    page.locator('.tone-scan summary').click(timeout=30000)
                    expect(page.locator('.tone-keys')).to_contain_text('52#')
                    expect(page.locator('.tone-summary-item')).to_contain_text('DTMF · 3')
                    page.locator('.tone-events button').last.click()
                    page.wait_for_function("document.querySelector('#audio-preview').currentTime > 0.2")
                    with page.expect_download() as tones:
                        page.locator('.tone-download').click()
                    assert 'DTMF,#,' in Path(tones.value.path()).read_text()
                    from test_rtty import fixture as rtty_audio_fixture, TEXT as RTTY_AUDIO_TEXT
                    x,fs = rtty_audio_fixture(inverted=True)
                    audio = np.real(x*np.exp(2j*np.pi*1000*np.arange(len(x))/fs)).astype(np.float32)
                    wave = Path(directory)/'rtty-audio.wav'
                    mp3 = Path(directory)/'rtty-audio.mp3'
                    wavfile.write(wave,fs,audio)
                    subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(wave),str(mp3)],check=True,timeout=20)
                    page.locator('#iq-file').set_input_files(str(mp3))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.rtty-text').first).to_have_text(RTTY_AUDIO_TEXT,timeout=30000)
                    expect(page.locator('#center-label')).to_contain_text('aucune fréquence RF')
                    link = page.get_by_role('link',name='Télécharger le texte RTTY candidat')
                    response = page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok and response.body()==RTTY_AUDIO_TEXT.encode()
                    assert page.locator('#metric-frames').inner_text()=='0'
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                with tempfile.TemporaryDirectory() as directory:
                    from test_afsk import fixture as afsk_fixture, TEXT as AFSK_TEXT
                    if os.environ.get('IQSCOPE_TEST_APRS_RADIO')=='1':
                        recorded_text = '>ARISS - International Space Station'
                        page.locator('#iq-file').set_input_files('corpus-cache/aprs-radio/ISSpkt.wav')
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                        expect(page.locator('.ax25-text')).to_have_text(recorded_text)
                        expect(page.locator('.ax25-addresses')).to_contain_text('RS0ISS → CQ')
                        expect(page.locator('#metric-frames')).to_have_text('1')
                        expect(page.locator('#center-label')).to_contain_text('aucune fréquence RF')
                        expect(page.locator('.aprs-position')).to_have_count(0)
                        response = page.request.get(urljoin(page.url,page.locator('#download').get_attribute('href')))
                        assert response.ok
                        recorded_report = response.json()
                        assert recorded_report['source_kind']=='receiver_audio'
                        assert recorded_report['center_frequency_hz'] is None
                        recorded_trial = next(t for t in recorded_report['wideband_trials'] if t['decoder']=='afsk1200_ax25')
                        assert len(recorded_trial['frames'])==1
                        assert recorded_trial['frames'][0]['fcs_valid']
                        assert recorded_trial['frames'][0]['fields']['text']==recorded_text
                        link = page.get_by_role('link',name='Télécharger les trames AX.25 validées')
                        response = page.request.get(urljoin(page.url,link.get_attribute('href')))
                        assert response.ok and response.json()==recorded_trial
                        page.screenshot(path='browser-artifacts/aprs-radio.png',full_page=True)
                    if os.environ.get('IQSCOPE_TEST_APRS_PICO')=='1':
                        reference = json.loads(Path('corpus-cache/aprs-pico/summary.json').read_text())
                        page.locator('#iq-file').set_input_files('corpus-cache/aprs-pico/aprs_pico_beacon_demo.wav')
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                        expect(page.locator('.aprs-position')).to_have_count(reference['checked_frames'])
                        expect(page.locator('.aprs-position').first).to_have_text('Position APRS : 48.755882°, 9.190105°')
                        expect(page.locator('.aprs-altitude').first).to_contain_text('1585 ft (483.1 m)')
                        expect(page.locator('.ax25-addresses').first).to_contain_text('DL3TG-9 → APPIPI')
                        expect(page.locator('#metric-frames')).to_have_text(str(reference['checked_frames']))
                        expect(page.locator('#center-label')).to_contain_text('aucune fréquence RF')
                        expect(page.locator('.aprs-motion')).to_have_count(0)
                        expect(page.locator('.aprs-telemetry')).to_have_count(0)
                        response = page.request.get(urljoin(page.url,page.locator('#download').get_attribute('href')))
                        assert response.ok
                        pico_report = response.json()
                        assert pico_report['source_kind']=='receiver_audio' and pico_report['center_frequency_hz'] is None
                        pico_trial = next(t for t in pico_report['wideband_trials'] if t['decoder']=='afsk1200_ax25')
                        assert [f['hex'] for f in pico_trial['frames']]==reference['frame_hex']
                        for frame in pico_trial['frames']:
                            assert frame['fcs_valid']
                            assert frame['clock_recovery']=='transition_fit' and 1194<frame['clock_baud']<1196
                            assert frame['timing_evidence']['residual_rms_symbols']<=.1
                            position = frame['fields']['aprs']
                            assert abs(position['latitude_deg']-48.755881719809096)<1e-12
                            assert abs(position['longitude_deg']-9.190105164782665)<1e-12
                            assert position['altitude_ft']==1585 and abs(position['altitude_m']-483.108)<1e-12
                        link = page.get_by_role('link',name='Télécharger les trames AX.25 validées')
                        response = page.request.get(urljoin(page.url,link.get_attribute('href')))
                        assert response.ok and response.json()==pico_trial
                        page.screenshot(path='browser-artifacts/aprs-pico.png',full_page=True)
                    audio,fs = afsk_fixture()
                    wave = Path(directory)/'afsk.wav'
                    mp3 = Path(directory)/'afsk.mp3'
                    wavfile.write(wave,fs,audio.astype(np.float32))
                    subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(wave),'-ar','24000','-b:a','64k',str(mp3)],check=True,timeout=20)
                    page.locator('#iq-file').set_input_files(str(mp3))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.ax25-text').first).to_have_text(AFSK_TEXT,timeout=30000)
                    expect(page.locator('.ax25-addresses').first).to_contain_text('N0CALL-1 → APRS')
                    assert int(page.locator('#metric-frames').inner_text())>=3
                    expect(page.locator('#center-label')).to_contain_text('aucune fréquence RF')
                    link = page.get_by_role('link',name='Télécharger les trames AX.25 validées')
                    response = page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok and len(response.json()['frames'])>=3
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                    from test_aprs import PAYLOAD as APRS_PAYLOAD
                    audio,fs = afsk_fixture(payload=APRS_PAYLOAD)
                    wavfile.write(wave,fs,audio.astype(np.float32))
                    page.locator('#iq-file').set_input_files(str(wave))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.aprs-position')).to_have_count(4,timeout=30000)
                    expect(page.locator('.aprs-position').first).to_have_text('Position APRS : 49.05833°, -72.02917°')
                    expect(page.locator('.aprs-motion').first).to_contain_text('Route 88° · vitesse 36 kn (18.52 m/s)')
                    expect(page.locator('.aprs-altitude').first).to_contain_text('1234 ft (376.1 m)')
                    expect(page.locator('.aprs-timestamp').first).to_contain_text('092345z · UTC · date complète inconnue')
                    expect(page.locator('.ax25-text').first).to_have_text(APRS_PAYLOAD.decode())
                    expect(page.locator('#frame-list b')).to_have_count(0)
                    expect(page.locator('#metric-frames')).to_have_text('4')
                    expect(page.locator('#center-label')).to_contain_text('aucune fréquence RF')
                    response = page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok
                    for frame in response.json()['frames']:
                        fields=frame['fields'];aprs=fields['aprs']
                        assert fields['payload_hex']==APRS_PAYLOAD.hex()
                        assert abs(aprs['latitude_deg']-49.058333333333)<1e-9
                        assert abs(aprs['longitude_deg']+72.029166666667)<1e-9
                        assert (aprs['course_deg'],aprs['speed_knots'],aprs['altitude_ft'])==(88,36,1234)
                    page.screenshot(path='browser-artifacts/aprs.png',full_page=True)
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                    from test_aprs_compressed import PAYLOAD as COMPRESSED_PAYLOAD
                    audio,fs=afsk_fixture(payload=COMPRESSED_PAYLOAD)
                    wavfile.write(wave,fs,audio.astype(np.float32))
                    page.locator('#iq-file').set_input_files(str(wave))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.aprs-position')).to_have_count(4,timeout=30000)
                    expect(page.locator('.aprs-position').first).to_have_text('Position APRS : 49.500000°, -72.750004°')
                    expect(page.locator('.aprs-format').first).to_contain_text('compressé en base 91')
                    expect(page.locator('.aprs-motion').first).to_contain_text('Route 88°')
                    expect(page.locator('.aprs-fix').first).to_contain_text('courant · source déclarée RMC')
                    expect(page.locator('.aprs-altitude')).to_have_count(0)
                    expect(page.locator('.ax25-text').first).to_have_text(COMPRESSED_PAYLOAD.decode())
                    expect(page.locator('#frame-list b')).to_have_count(0)
                    expect(page.locator('#metric-frames')).to_have_text('4')
                    response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok
                    for frame in response.json()['frames']:
                        fields=frame['fields'];aprs=fields['aprs']
                        assert fields['payload_hex']==COMPRESSED_PAYLOAD.hex()
                        assert aprs['format']=='compressed' and aprs['course_deg']==88
                        assert abs(aprs['longitude_deg']+72.75)<1/190463
                    page.screenshot(path='browser-artifacts/aprs-compressed.png',full_page=True)
                    for payload,selector,expected in ((b'=/5L!!<*e7OS]S compressed example','.aprs-altitude','10004.5 ft'),
                                                      (b'=/5L!!<*e7>{?! compressed example','.aprs-range','Portée radio déclarée'),
                                                      (b'=/5L!!<*e7OS]S/A=001234','.aprs-altitude-unresolved','aucune valeur sélectionnée')):
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                        audio,fs=afsk_fixture(payload=payload)
                        wavfile.write(wave,fs,audio.astype(np.float32))
                        page.locator('#iq-file').set_input_files(str(wave))
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator(selector)).to_have_count(4,timeout=30000)
                        expect(page.locator(selector).first).to_contain_text(expected)
                        expect(page.locator('.aprs-motion')).to_have_count(0)
                        if selector!='.aprs-altitude':expect(page.locator('.aprs-altitude')).to_have_count(0)
                        expect(page.locator('#metric-frames')).to_have_text('4')
                    from test_aprs_entities import OBJECT_UI, ITEM as APRS_ITEM, RETRACTED
                    for payload,kind,name in ((OBJECT_UI,'object','<b>TEST  '),(APRS_ITEM,'item','AID #2')):
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                        audio,fs=afsk_fixture(payload=payload)
                        wavfile.write(wave,fs,audio.astype(np.float32))
                        page.locator('#iq-file').set_input_files(str(wave))
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('.aprs-entity')).to_have_count(4,timeout=30000)
                        expect(page.locator('.aprs-entity').first).to_contain_text(name.strip())
                        expect(page.locator('.aprs-entity').first).to_contain_text('annoncé actif')
                        assert page.locator('.aprs-entity').first.evaluate('el=>getComputedStyle(el).whiteSpace')=='pre-wrap'
                        expect(page.locator('.aprs-entity-source').first).to_contain_text('Annonce de N0CALL-1')
                        expect(page.locator('.aprs-position')).to_have_count(4)
                        expect(page.locator('.aprs-entity b')).to_have_count(0)
                        expect(page.locator('.ax25-text i')).to_have_count(0)
                        expect(page.locator('.ax25-text').first).to_have_text(payload.decode())
                        expect(page.locator('#metric-frames')).to_have_text('4')
                        response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                        assert response.ok
                        for frame in response.json()['frames']:
                            fields=frame['fields'];aprs=fields['aprs']
                            assert fields['payload_hex']==payload.hex()
                            assert aprs['entity']['kind']==kind and aprs['entity']['name']==name
                            assert aprs['position_subject']=='named_entity'
                            assert 'messaging_capability_reported' not in aprs
                        if kind=='object':page.screenshot(path='browser-artifacts/aprs-object.png',full_page=True)
                    for payload in (RETRACTED,APRS_ITEM.replace(b'!',b'_',1)):
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                        audio,fs=afsk_fixture(payload=payload)
                        wavfile.write(wave,fs,audio.astype(np.float32))
                        page.locator('#iq-file').set_input_files(str(wave))
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('.aprs-entity-retracted')).to_have_count(4,timeout=30000)
                        expect(page.locator('.aprs-entity').first).to_contain_text('retrait déclaré')
                        expect(page.locator('.aprs-position')).to_have_count(0)
                        expect(page.locator('.aprs-motion')).to_have_count(0)
                        expect(page.locator('#metric-frames')).to_have_text('4')
                        response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                        assert response.ok
                        for frame in response.json()['frames']:
                            aprs=frame['fields']['aprs']
                            assert aprs['status']=='retracted_entity' and aprs['entity']['state_reported']=='killed'
                            assert 'latitude_deg' not in aprs and 'longitude_deg' not in aprs
                    page.screenshot(path='browser-artifacts/aprs-retraction.png',full_page=True)
                    from test_aprs_telemetry import PAYLOAD as TELEMETRY_PAYLOAD, MIC as TELEMETRY_MIC, INVALID as TELEMETRY_INVALID
                    for payload,sequence in ((TELEMETRY_PAYLOAD,'005'),(TELEMETRY_MIC,'MIC')):
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                        audio,fs=afsk_fixture(payload=payload)
                        wavfile.write(wave,fs,audio.astype(np.float32))
                        page.locator('#iq-file').set_input_files(str(wave))
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('.aprs-telemetry')).to_have_count(4,timeout=30000)
                        expect(page.locator('.aprs-telemetry').first).to_contain_text('séquence '+sequence)
                        expect(page.locator('.aprs-telemetry-analog').first).to_have_text('A1=199 · A2=0 · A3=255 · A4=73 · A5=123')
                        expect(page.locator('.aprs-telemetry-digital').first).to_have_text('B1=0 · B2=1 · B3=1 · B4=0 · B5=1 · B6=0 · B7=0 · B8=1')
                        expect(page.locator('.aprs-telemetry-scope').first).to_contain_text('non appliqués')
                        expect(page.locator('.aprs-position')).to_have_count(0)
                        expect(page.locator('.aprs-telemetry-comment b')).to_have_count(0)
                        expect(page.locator('.ax25-text').first).to_have_text(payload.decode())
                        expect(page.locator('#metric-frames')).to_have_text('4')
                        expect(page.locator('#center-label')).to_contain_text('aucune fréquence RF')
                        response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                        assert response.ok
                        for frame in response.json()['frames']:
                            fields=frame['fields'];t=fields['aprs']['telemetry']
                            assert fields['payload_hex']==payload.hex()
                            assert t['analog_raw']==[199,0,255,73,123] and t['digital_raw']=='01101001'
                            assert t['sequence']['raw']==sequence
                            assert 'physical_values' not in t and 'digital_active' not in t
                        if sequence=='005':
                            expect(page.locator('.aprs-telemetry-comment').first).to_contain_text('<b>telemetry</b>')
                            page.screenshot(path='browser-artifacts/aprs-telemetry.png',full_page=True)
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                    audio,fs=afsk_fixture(payload=TELEMETRY_INVALID)
                    wavfile.write(wave,fs,audio.astype(np.float32))
                    page.locator('#iq-file').set_input_files(str(wave))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.aprs-telemetry-unresolved')).to_have_count(4,timeout=30000)
                    expect(page.locator('.aprs-telemetry')).to_have_count(0)
                    expect(page.locator('.aprs-telemetry-analog')).to_have_count(0)
                    expect(page.locator('#metric-frames')).to_have_text('4')
                    response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok
                    for frame in response.json()['frames']:
                        assert frame['fields']['payload_hex']==TELEMETRY_INVALID.hex()
                        assert 'telemetry' not in frame['fields']['aprs']
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                    from test_aprs_calibration import receiver_fixture as calibration_fixture, PAYLOADS as CALIBRATION_PAYLOADS
                    audio,fs=calibration_fixture()
                    wavfile.write(wave,fs,audio.astype(np.float32))
                    page.locator('#iq-file').set_input_files(str(wave))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.aprs-telemetry')).to_have_count(2,timeout=30000)
                    expect(page.locator('.aprs-telemetry-definition')).to_have_count(4)
                    expect(page.locator('.aprs-telemetry-calibrated')).to_have_count(5)
                    expect(page.locator('.aprs-telemetry-calibrated').first).to_contain_text('Battery » · brut 199 → 1034.8 v/100')
                    expect(page.locator('.aprs-telemetry-calibrated').nth(1)).to_contain_text('brut 0 → -32 deg.F')
                    expect(page.locator('.aprs-telemetry-project')).to_have_text('Projet déclaré : Balloon <b>')
                    expect(page.locator('.aprs-telemetry-project b')).to_have_count(0)
                    expect(page.locator('.aprs-telemetry-labeled-bit').first).to_contain_text('Click : non indiqué')
                    expect(page.locator('.aprs-telemetry-provenance')).to_contain_text('EQNS : trame 4')
                    expect(page.locator('#metric-frames')).to_have_text('6')
                    expect(page.locator('#center-label')).to_contain_text('aucune fréquence RF')
                    response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok
                    calibrated_frames=response.json()['frames']
                    assert len(calibrated_frames)==6
                    before=calibrated_frames[0]['fields']['aprs']['telemetry']
                    after=calibrated_frames[-1]['fields']['aprs']['telemetry']
                    assert 'analog_channels' not in before
                    assert before['analog_raw']==after['analog_raw']==[199,0,255,73,123]
                    assert abs(after['analog_channels'][0]['value']-1034.8)<1e-9
                    assert after['analog_channels'][0]['unit']=='v/100'
                    assert after['definition_context']['definitions']['EQNS']['frame_hex']==calibrated_frames[3]['hex']
                    assert after['definition_context']['definitions']['EQNS']['received_end_seconds']<calibrated_frames[-1]['time_seconds']
                    page.screenshot(path='browser-artifacts/aprs-calibration.png',full_page=True)
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                    unrelated=[p.replace(b'N0CALL-1 ',b'SECOND   ') for p in CALIBRATION_PAYLOADS]
                    audio,fs=calibration_fixture(payloads=unrelated)
                    wavfile.write(wave,fs,audio.astype(np.float32))
                    page.locator('#iq-file').set_input_files(str(wave))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.aprs-telemetry')).to_have_count(2,timeout=30000)
                    expect(page.locator('.aprs-telemetry-definition')).to_have_count(4)
                    expect(page.locator('.aprs-telemetry-calibrated')).to_have_count(0)
                    expect(page.locator('.aprs-telemetry-project')).to_have_count(0)
                    expect(page.locator('#metric-frames')).to_have_text('6')
                    response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok
                    assert 'analog_channels' not in response.json()['frames'][-1]['fields']['aprs']['telemetry']
                    from test_aprs_comment_telemetry import PAYLOAD as COMMENT_TELEMETRY, MINIMAL as COMMENT_MINIMAL, INVALID as COMMENT_INVALID
                    for payload,minimal in ((COMMENT_TELEMETRY,False),(COMMENT_MINIMAL,True)):
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                        audio,fs=calibration_fixture(payloads=[payload]*4)
                        wavfile.write(wave,fs,audio.astype(np.float32))
                        page.locator('#iq-file').set_input_files(str(wave))
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('.aprs-telemetry')).to_have_count(4,timeout=30000)
                        expect(page.locator('.aprs-position')).to_have_count(4)
                        expect(page.locator('#metric-frames')).to_have_text('4')
                        expect(page.locator('.aprs-telemetry').first).to_contain_text('base 91 · séquence '+('0' if minimal else '7544'))
                        expect(page.locator('.aprs-telemetry-analog').first).to_have_text('A1=0' if minimal else 'A1=1472 · A2=1564 · A3=1656 · A4=1748 · A5=1840')
                        if minimal:
                            expect(page.locator('.aprs-telemetry-digital')).to_have_count(0)
                            expect(page.locator('.aprs-telemetry-digital-missing')).to_have_count(4)
                        else:
                            expect(page.locator('.aprs-telemetry-digital').first).to_have_text('B1=1 · B2=0 · B3=0 · B4=0 · B5=0 · B6=0 · B7=0 · B8=0')
                        expect(page.locator('.aprs-telemetry-comment b')).to_have_count(0)
                        expect(page.locator('.ax25-text').first).to_have_text(payload.decode())
                        response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                        assert response.ok
                        for frame in response.json()['frames']:
                            value=frame['fields']['aprs'];t=value['telemetry']
                            assert value['status']=='decoded_position' and t['encoding']=='base91_comment'
                            assert frame['fields']['payload_hex']==payload.hex()
                            if minimal:assert 'digital_bits' not in t and len(t['analog_raw'])==1
                            else:assert t['digital_word_raw']==1 and t['digital_raw']=='10000000'
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                    audio,fs=calibration_fixture(payloads=[*CALIBRATION_PAYLOADS[1:5],COMMENT_TELEMETRY])
                    wavfile.write(wave,fs,audio.astype(np.float32))
                    page.locator('#iq-file').set_input_files(str(wave))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.aprs-telemetry-calibrated')).to_have_count(5,timeout=30000)
                    expect(page.locator('.aprs-telemetry-calibrated').first).to_contain_text('brut 1472 → 7654.4 v/100')
                    expect(page.locator('.aprs-telemetry-labeled-bit').first).to_contain_text('Click : indiqué')
                    expect(page.locator('.aprs-position')).to_have_count(1)
                    expect(page.locator('#metric-frames')).to_have_text('5')
                    response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok
                    value=response.json()['frames'][-1]['fields']['aprs']
                    assert abs(value['telemetry']['analog_channels'][0]['value']-7654.4)<1e-9
                    assert value['telemetry']['digital_channels'][0]['matches_declared_sense'] is True
                    page.screenshot(path='browser-artifacts/aprs-comment-telemetry.png',full_page=True)
                    expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                    audio,fs=calibration_fixture(payloads=[COMMENT_INVALID]*4)
                    wavfile.write(wave,fs,audio.astype(np.float32))
                    page.locator('#iq-file').set_input_files(str(wave))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.aprs-comment-telemetry-unresolved')).to_have_count(4,timeout=30000)
                    expect(page.locator('.aprs-telemetry')).to_have_count(0)
                    expect(page.locator('.aprs-position')).to_have_count(4)
                    expect(page.locator('#metric-frames')).to_have_text('4')
                    response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                    assert response.ok
                    assert all('telemetry' not in f['fields']['aprs'] for f in response.json()['frames'])
                    for payload,status,label in ((b'!4903.5 N/07201.75W>','ambiguous_position','ambiguë'),
                                                 (b'!0000.00N\\00000.00W.','null_position','inconnue')):
                        expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                        audio,fs=afsk_fixture(payload=payload)
                        wavfile.write(wave,fs,audio.astype(np.float32))
                        page.locator('#iq-file').set_input_files(str(wave))
                        page.get_by_role('button',name='Analyser automatiquement').click()
                        expect(page.locator('.aprs-position-unresolved')).to_have_count(4,timeout=30000)
                        expect(page.locator('.aprs-position-unresolved').first).to_contain_text(label)
                        expect(page.locator('.aprs-position')).to_have_count(0)
                        expect(page.locator('#metric-frames')).to_have_text('4')
                        response=page.request.get(urljoin(page.url,link.get_attribute('href')))
                        assert response.ok
                        for frame in response.json()['frames']:
                            aprs=frame['fields']['aprs']
                            assert aprs['status']==status and 'latitude_deg' not in aprs and 'longitude_deg' not in aprs
                expect(page.locator('#status-text')).to_have_text(re.compile('^Analyse terminée'),timeout=30000)
                if os.environ.get('IQSCOPE_TEST_PSK_RADIO')=='1':
                    import hashlib
                    page.locator('#input-kind').select_option('audio')
                    page.locator('#seconds').fill('20')
                    page.locator('#iq-file').set_input_files(str(Path('corpus-cache/psk-radio/pwsat2.wav').resolve()))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.psk-ax25-integrity')).to_have_count(4,timeout=30000)
                    expect(page.locator('.psk-gain-recovery')).to_have_count(1)
                    expect(page.locator('.ax25-addresses').first).to_contain_text('PWSAT2')
                    expect(page.locator('#metric-frames')).to_have_text('4')
                    expect(page.locator('#center-label')).to_contain_text('aucune fréquence RF')
                    with page.expect_download() as event:
                        page.get_by_role('link',name='Télécharger la charge utile AX.25 BPSK',exact=True).first.click()
                    payload=Path(event.value.path()).read_bytes()
                    assert len(payload)==180
                    assert hashlib.sha256(payload).hexdigest()=='4171091c943892f60041564c49e595dc1888a0c19fcc19914b904cf31d92b86c'
                if os.environ.get('IQSCOPE_TEST_PSK_RADIO')=='1':
                    page.locator('#iq-file').set_input_files(str(Path('corpus-cache/psk-radio/picsat.wav').resolve()))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.psk-context-recovery')).to_be_visible(timeout=30000)
                    expect(page.locator('.ax25-addresses').first).to_contain_text('PICSAT-2')
                    expect(page.locator('.psk-candidate')).to_have_count(1)
                    expect(page.locator('#metric-frames')).to_have_text('1')
                    with page.expect_download() as payload_event:
                        page.get_by_role('link',name='Télécharger la charge utile AX.25 BPSK',exact=True).click()
                    payload=Path(payload_event.value.path()).read_bytes()
                    assert len(payload)==114
                    assert hashlib.sha256(payload).hexdigest()=='2c95b8abea7c459f8ca46c6315375036017b3d93d5f4f47f3e76a1eae61674f7'
                    with page.expect_download() as event:
                        page.get_by_role('link',name='Télécharger le rapport AX.25 BPSK',exact=True).click()
                    diagnostic=json.loads(Path(event.value.path()).read_text())
                    assert len(diagnostic['frames'])==1 and diagnostic['frames'][0]['fcs_valid']
                    assert diagnostic['length_rejected']>0
                    assert diagnostic['crc_rejected']==0
                if os.environ.get('IQSCOPE_TEST_PSK_RADIO')=='1':
                    page.locator('#iq-file').set_input_files(str(Path('corpus-cache/psk-radio/ao73.wav').resolve()))
                    page.get_by_role('button',name='Analyser automatiquement').click()
                    expect(page.locator('.ao40-frame')).to_have_count(1,timeout=30000)
                    expect(page.locator('.ao40-frame')).to_contain_text('256 octets')
                    expect(page.locator('.ao40-validation')).to_contain_text('Aucun CRC')
                    expect(page.locator('.funcube-telemetry')).to_contain_text('Profil FUNcube-1 FM candidat')
                    expect(page.locator('.funcube-measurement').filter(has_text='Tension batterie')).to_have_text('Tension batterie : 8140 mV')
                    expect(page.locator('.funcube-measurement').filter(has_text='Courant système')).to_have_text('Courant système : 206 mA')
                    expect(page.locator('.funcube-sequence')).to_contain_text('2543')
                    with page.expect_download() as telemetry_event:
                        page.get_by_role('link',name='Télécharger la télémétrie FUNcube (JSON)',exact=True).click()
                    telemetry=json.loads(Path(telemetry_event.value.path()).read_text())
                    assert telemetry['sequence_number']==2543 and telemetry['source_validity']['eps']
                    assert telemetry['identity_confirmed'] is False
                    expect(page.locator('#metric-frames')).to_have_text('0')
                    with page.expect_download() as event:
                        page.get_by_role('link',name='Télécharger la charge utile AO-40',exact=True).click()
                    payload=Path(event.value.path()).read_bytes()
                    assert len(payload)==256
                    assert hashlib.sha256(payload).hexdigest()=='220bb05857d4220084ca46bcb7e48759226935627a25767144d588dc4a43b112'
                live_requests=[]
                page.on('request',lambda request: live_requests.append(request.post_data_json) if request.url.endswith('/api/live/analyze') and request.method=='POST' else None)
                page.get_by_role('tab',name='SDR en direct').click()
                assert page.locator('#live-panel').is_visible()
                assert page.locator('#live-frequency').input_value() == '100'
                expect(page.locator('#live-buffer')).to_contain_text('maximum 4.000 s',timeout=30000)
                page.locator('#auto-live').uncheck()
                expect(page.locator('#live-experimental-lora')).not_to_be_checked()
                page.locator('#live-experimental-lora').check()
                with page.expect_request(lambda request: request.url.endswith('/api/live/analyze') and request.method=='POST' and request.post_data_json.get('experimental_lora') is True,timeout=30000) as live_request:
                    page.locator('#auto-live').check()
                assert live_request.value.post_data_json['experimental_lora'] is True
                expect(page.locator('.lora-experimental-mode')).to_contain_text('LoRa expérimental activé',timeout=30000)
                expect(page.locator('.lora-payload-text')).to_have_text('HELLO',timeout=30000)
                expect(page.locator('#live-coverage')).to_contain_text('Fenêtre analysée',timeout=30000)
                request_count=len(live_requests)
                page.wait_for_timeout(4500)
                assert len(live_requests)==request_count,'Unchanged SDR window was automatically analyzed again'
                with page.expect_request(lambda request: request.url.endswith('/api/live/analyze') and request.method=='POST' and request.post_data_json.get('experimental_lora') is False,timeout=30000):
                    page.locator('#live-experimental-lora').uncheck()
                expect(page.locator('.lora-experimental-mode')).to_have_count(0,timeout=30000)
                expect(page.locator('#live-coverage')).to_contain_text('Recouvrement',timeout=30000)
                page.locator('#auto-live').uncheck()
                binary=page.get_by_role('link',name='Télécharger la charge utile LoRa')
                response=page.request.get(urljoin(page.url,binary.get_attribute('href')))
                assert response.ok and response.body()==b'HELLO'

                expect(page.locator('#live-packet-list .live-packet')).to_have_count(1,timeout=30000)
                expect(page.locator('.live-packet-observations')).to_contain_text('standard')
                expect(page.locator('.live-packet-observations')).to_contain_text('expérimental')
                history=page.request.get(urljoin(page.url,'/api/live/frames')).json()
                assert len(history['events'])==1 and history['events'][0]['observation_count']>=2
                assert history['events'][0]['payload_hex']==b'HELLO'.hex()
                with page.expect_download() as packet_download:
                    page.get_by_role('link',name='Télécharger ce paquet LoRa').click()
                with tempfile.TemporaryDirectory() as download_directory:
                    target=Path(download_directory)/'history-payload.bin'
                    packet_download.value.save_as(str(target))
                    assert target.read_bytes()==b'HELLO'

                # A long frame crosses the former one-second receive boundary.
                injected=page.request.post(urljoin(page.url,'/test/long-frame'),headers={'X-IQScope':'local'})
                assert injected.ok and injected.json()['buffered_seconds']==4
                page.locator('#auto-live').check()
                expect(page.locator('.fm-ax25-integrity')).to_have_count(1,timeout=30000)
                expect(page.locator('#live-buffer')).to_contain_text('4.000 s · maximum 4.000 s')
                expect(page.locator('#live-coverage')).to_contain_text('Fenêtre analysée : 4.000 s',timeout=30000)
                from test_live_afsk import PAYLOAD as LONG_LIVE_PAYLOAD
                expect(page.locator('.ax25-text')).to_have_text(LONG_LIVE_PAYLOAD.decode())
                response=page.request.get(urljoin(page.url,page.locator('#download').get_attribute('href')))
                long_report=response.json()
                assert long_report['source_window_limits']=={'samples':1024000,'seconds':4}
                assert long_report['source_sample_end']-long_report['source_sample_start']==1024000
                long_trial=next(t for t in long_report['wideband_trials'] if t['decoder']=='afsk1200_fm_ax25')
                assert len(long_trial['frames'])==1 and long_trial['frames'][0]['fcs_valid']
                assert bytes.fromhex(long_trial['frames'][0]['fields']['payload_hex'])==LONG_LIVE_PAYLOAD
                response=page.request.get(urljoin(page.url,page.locator('.ax25-kiss-download').get_attribute('href')))
                assert response.ok and response.body()==b'\xc0\x00'+bytes.fromhex(long_trial['frames'][0]['hex'])[:-2]+b'\xc0'
                page.locator('#auto-live').uncheck()
                page.screenshot(path='browser-artifacts/live-long-ax25.png',full_page=True)

                # A packet crossing t=4 s is cut in both disjoint [0,4]/[4,8]
                # windows. Automatic sample-clock overlap must examine [2,6].
                injected=page.request.post(urljoin(page.url,'/test/boundary/start'),headers={'X-IQScope':'local'})
                assert injected.ok and injected.json()['received_samples']==4*256000
                with page.expect_request(lambda request: request.url.endswith('/api/live/analyze') and request.method=='POST',timeout=30000):
                    page.locator('#auto-live').check()
                expect(page.locator('.fm-ax25-integrity')).to_have_count(0,timeout=30000)
                response=page.request.get(urljoin(page.url,page.locator('#download').get_attribute('href')))
                first_boundary_report=response.json()
                assert first_boundary_report['source_sample_start']==0 and first_boundary_report['source_sample_end']==4*256000
                expect(page.locator('#live-schedule')).to_contain_text('recouvrement visé 2.000 s')
                count_before_step=len(live_requests)
                advanced=page.request.post(urljoin(page.url,'/test/boundary/advance'),headers={'X-IQScope':'local'})
                assert advanced.ok and advanced.json()['received_samples']==5*256000
                page.wait_for_timeout(1250)
                assert len(live_requests)==count_before_step,'Less than half a window triggered another automatic job'
                with page.expect_request(lambda request: request.url.endswith('/api/live/analyze') and request.method=='POST',timeout=30000):
                    advanced=page.request.post(urljoin(page.url,'/test/boundary/advance'),headers={'X-IQScope':'local'})
                assert advanced.ok and advanced.json()['received_samples']==6*256000
                expect(page.locator('.fm-ax25-integrity')).to_have_count(1,timeout=30000)
                expect(page.locator('.ax25-text')).to_have_text(LONG_LIVE_PAYLOAD.decode())
                expect(page.locator('#live-coverage')).to_contain_text('Recouvrement avec la précédente : 2.000 s.',timeout=30000)
                response=page.request.get(urljoin(page.url,page.locator('#download').get_attribute('href')))
                overlap_report=response.json()
                assert overlap_report['source_sample_start']==2*256000 and overlap_report['source_sample_end']==6*256000
                overlap_frame=next(t for t in overlap_report['wideband_trials'] if t['decoder']=='afsk1200_fm_ax25')['frames'][0]
                assert overlap_frame['fcs_valid'] and bytes.fromhex(overlap_frame['fields']['payload_hex'])==LONG_LIVE_PAYLOAD
                response=page.request.get(urljoin(page.url,page.locator('.ax25-kiss-download').get_attribute('href')))
                assert response.ok and response.body()==b'\xc0\x00'+bytes.fromhex(overlap_frame['hex'])[:-2]+b'\xc0'
                page.locator('#auto-live').uncheck()
                page.screenshot(path='browser-artifacts/live-overlap-ax25.png',full_page=True)

                expect(page.locator('#live-ax25-list .live-ax25-event')).to_have_count(1,timeout=30000)
                expect(page.locator('.live-ax25-content')).to_have_text(LONG_LIVE_PAYLOAD.decode())
                retained=page.request.get(urljoin(page.url,'/api/live/ax25/frames')).json()
                event_id=retained['events'][0]['id']
                assert retained['events'][0]['hex']==overlap_frame['hex']
                # Explicitly repeat this snapshot to check event merging without
                # changing the automatic sample-clock cadence.
                repeated=page.request.post(urljoin(page.url,'/api/live/analyze'),headers={'X-IQScope':'local'},data={})
                assert repeated.status==202
                repeated_id=repeated.json()['id']
                for _ in range(120):
                    repeated_job=page.request.get(urljoin(page.url,f'/api/jobs/{repeated_id}')).json()
                    if repeated_job['status'] in ('completed','failed'):break
                    page.wait_for_timeout(250)
                assert repeated_job['status']=='completed',repeated_job
                expect(page.locator('.live-ax25-observations')).to_contain_text('2 observation(s)',timeout=30000)
                retained=page.request.get(urljoin(page.url,'/api/live/ax25/frames')).json()
                assert len(retained['events'])==1 and retained['events'][0]['id']==event_id
                history_kiss=page.get_by_role('link',name='Télécharger l’historique AX.25 (KISS)',exact=True)
                response=page.request.get(urljoin(page.url,history_kiss.get_attribute('href')))
                assert response.ok and response.body()==b'\xc0\x00'+bytes.fromhex(overlap_frame['hex'])[:-2]+b'\xc0'
                # The next disjoint tail has no complete packet. The history
                # must still display and export the earlier received frame.
                page.locator('#auto-live').check()
                for _ in range(2):
                    advanced=page.request.post(urljoin(page.url,'/test/boundary/advance'),headers={'X-IQScope':'local'})
                    assert advanced.ok
                expect(page.locator('.fm-ax25-integrity')).to_have_count(0,timeout=30000)
                expect(page.locator('#live-ax25-list .live-ax25-event')).to_have_count(1)
                with page.expect_download() as history_frame_download:
                    page.get_by_role('link',name='Télécharger cette trame AX.25',exact=True).click()
                assert Path(history_frame_download.value.path()).read_bytes()==bytes.fromhex(overlap_frame['hex'])
                page.locator('#auto-live').uncheck()
                page.screenshot(path='browser-artifacts/live-ax25-history.png',full_page=True)
                with page.expect_download() as archived_json_download:
                    page.get_by_role('link',name='Télécharger l’historique AX.25 (JSON)',exact=True).click()
                saved_history_bytes=Path(archived_json_download.value.path()).read_bytes()
                reset=page.request.post(urljoin(page.url,'/test/boundary/start'),headers={'X-IQScope':'local'})
                assert reset.ok
                expect(page.locator('#live-ax25-list .live-ax25-event')).to_have_count(0,timeout=30000)

                with tempfile.TemporaryDirectory() as archive_directory:
                    archived_path=Path(archive_directory)/'historique-été.json'
                    archived_path.write_bytes(saved_history_bytes)
                    page.get_by_role('tab',name='Historique',exact=True).click()
                    page.locator('#archive-file').set_input_files(str(archived_path))
                    page.get_by_role('button',name='Ouvrir l’historique',exact=True).click()
                    expect(page.locator('.archive-ax25-event')).to_have_count(1,timeout=30000)
                    expect(page.locator('.archive-ax25-content')).to_have_text(LONG_LIVE_PAYLOAD.decode())
                    expect(page.locator('#archive-summary')).to_contain_text('historique-été.json')
                    expect(page.locator('#analysis-plots')).not_to_be_visible()
                    assert page.request.get(urljoin(page.url,'/api/live/ax25/frames')).json()['events']==[]
                    with page.expect_download() as restored_kiss:
                        page.get_by_role('link',name='Télécharger l’historique relu (KISS)',exact=True).click()
                    assert Path(restored_kiss.value.path()).read_bytes()==b'\xc0\x00'+bytes.fromhex(overlap_frame['hex'])[:-2]+b'\xc0'
                    with page.expect_download() as restored_wire:
                        page.get_by_role('link',name='Télécharger la trame archivée',exact=True).click()
                    assert Path(restored_wire.value.path()).read_bytes()==bytes.fromhex(overlap_frame['hex'])
                    corrupt=json.loads(saved_history_bytes)
                    h=corrupt['events'][0]['hex'];corrupt['events'][0]['hex']=h[:-2]+('00' if h[-2:]!='00' else '01')
                    archived_path.write_text(json.dumps(corrupt))
                    page.locator('#archive-file').set_input_files(str(archived_path))
                    page.get_by_role('button',name='Ouvrir l’historique',exact=True).click()
                    expect(page.locator('#status-text')).to_contain_text('invalid FCS',timeout=30000)
                    expect(page.locator('.archive-ax25-event')).to_have_count(0)
                    expect(page.locator('#archive-kiss')).not_to_be_visible()
                    archived_path.write_bytes(saved_history_bytes)
                    page.locator('#archive-file').set_input_files(str(archived_path))
                    page.get_by_role('button',name='Ouvrir l’historique',exact=True).click()
                    expect(page.locator('.archive-ax25-event')).to_have_count(1,timeout=30000)
                if os.environ.get('IQSCOPE_TEST_AX25_IQ')=='1':
                    page.locator('#archive-file').set_input_files('corpus-cache/aprs-iq/results/fm-ax25-history-replay.json')
                    page.get_by_role('button',name='Ouvrir l’historique',exact=True).click()
                    expect(page.locator('.archive-ax25-event')).to_have_count(5,timeout=30000)
                    expect(page.locator('.archive-ax25-unresolved')).to_have_count(3)
                    with page.expect_download() as reviewed_json:
                        page.get_by_role('link',name='Télécharger l’historique relu (JSON)',exact=True).click()
                    reviewed_history=json.loads(Path(reviewed_json.value.path()).read_text())
                    assert all(e['fcs_valid'] and e['fields']['pid'] is None and not e['fields']['payload_hex'] for e in reviewed_history['events'])
                page.screenshot(path='browser-artifacts/ax25-archive.png',full_page=True)

                page.set_viewport_size({'width':390,'height':844})
                assert page.evaluate('() => document.documentElement.scrollWidth <= innerWidth')
                page.screenshot(path='browser-artifacts/mobile.png', full_page=True)
                assert not errors, errors
            except BaseException:
                Path('browser-artifacts').mkdir(exist_ok=True)
                page.screenshot(path='browser-artifacts/failure.png',full_page=True)
                raise
            finally:
                browser.close()
                browser = None
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == '__main__':
    main()
