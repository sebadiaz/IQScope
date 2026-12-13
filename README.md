# IQScope

Local radio explorer with a French web interface, offline IQ analysis and an
initial live RTL-SDR adapter. DSP settings are selected automatically for the
implemented decoder trials. This is version 0.5, an early implementation of the
[broader technical plan](docs/SPECIFICATIONS_TECHNIQUES.md).

[Détection automatique DTMF, ZVEI-1, CCIR et CTCSS et exemples WAV et IQ](docs/TONALITES.md)

## Start the interface

Python 3.10+ is required. Linux is the initial target platform.

```bash
git clone https://github.com/sebadiaz/IQScope.git
cd IQScope
python -m venv .venv
source .venv/bin/activate
python -m pip install .
iqscope serve
```

Open **http://127.0.0.1:8765** in a browser. Use `iqscope serve --port 9000` to
choose another local port. The server deliberately listens on loopback only.

The interface includes:

- SigMF/raw IQ, stereo WAV IQ and SDRangel `.sdriq` import;
- spectrum and waterfall (sampled time windows for files);
- automatically detected spectral bands and expandable audio candidates;
- validated ADS-B packet bytes and a small set of parsed fields;
- automatic RTTY text candidates, parameters and framing evidence;
- live spectrum updates from a local `rtl_tcp` server;
- JSON report download and a built-in synthetic FM/carrier demonstration.

There is no dependency on a hosted website or cloud service.

## Recorded IQ files

In the **Fichier IQ** tab, select `.sigmf-data` and its `.sigmf-meta`. SigMF
supplies the sample rate, format and center frequency. For raw `.cf32`, enter
the sample rate; the assumed representation is little-endian complex float32.
Raw files without RF metadata use relative frequencies.

Supported SigMF types: `cf32_le`, `cf32_be`, `ci16_le`, `ci16_be`, `cu8`.
Only single-channel, single-capture, zero-offset metadata is currently supported.

The web import limit is **128 MiB per file**, eight uploads and 256 MiB total per
server session. An analysis reads at most **8 million complex samples** from the
selected start (zero by default), and may cover less than the requested duration. Data is loaded
into memory within that bound; this is not yet a full streaming file pipeline.

Choose **Début dans le fichier**, or use **Fenêtre précédente/suivante**, to
inspect later IQ without reading preceding samples into the DSP window. The CLI
accepts `--start-seconds`. Source sample indices and window-relative decoder
timing are preserved in the reports. See [IQ file windows](docs/IQ_FILE_WINDOWS.md).

For automatic traversal, enable **Parcourir automatiquement le fichier IQ**
or run `iqscope scan recording.wav --seconds 10 --max-windows 8 --out scan-results`.
The bounded pass uses overlapping windows, reports the IQ range actually read,
and preserves per-window reports and exports. The UI can stop between windows;
both UI and CLI can resume in a new pass. A chronological CRC-rechecked catalogue
groups estimated ADS-B, AIS, AX.25 and supported LoRa PHY events across overlaps,
with source-window references, family filters and exact byte downloads. Grouping
is heuristic; it does not establish a count of unique physical packets. The scan
also exports detected spectral bands to CSV with their source-window ranges.
See [automatic IQ file traversal](docs/IQ_FILE_SCAN.md).

AIS GMSK reception now searches channels automatically and checks HDLC/FCS before
displaying declared MMSI, positions, speed and selected static message fields.
JSON and received-byte exports are available in file/live results and automatic
scan catalogues. A pinned original-IQ prefix and an independent message-field
oracle are checked separately. See [AIS scope and validation](docs/AIS.md).

The last 32 analysis jobs are retained, then older completed jobs are removed.
Uploaded sources and derived files are temporary and removed on normal server
shutdown. Download results before closing the server; there is no durable server storage.

### SDRangel example recordings

[SDRangel's IQ examples](https://www.sdrangel.org/iq-files/) provide real captures
across 15 signal families/cases. Their WAV IQ files and `.sdriq` files can now be
opened directly: the sample rate is read from the header. WAV must contain two
channels, I followed by Q; a mono audio WAV is rejected. WAV `auxi` center-frequency
metadata is used when present, otherwise frequencies remain relative.

Supported WAV layouts: little-endian RIFF/RF64, PCM 8/16/24/32 and IEEE float
32/64. WAVE_FORMAT_EXTENSIBLE and RIFX are not supported. SDRangel `.sdriq`
requires the 32-byte CRC-checked header and 16-bit or 24-bit samples; its 24-bit
samples are stored in 32-bit signed containers, not packed in three bytes.

Extract ZIPs before using ordinary import. For recordings larger than the web
upload limit, use the CLI to create a complete, bounded SigMF excerpt:

```bash
iqscope convert recording.wav --seconds 3 --out excerpt
```

Upload the resulting `excerpt.sigmf-data` and `excerpt.sigmf-meta`. The converter
also accepts `.sdriq` and existing supported IQ inputs, and refuses to overwrite
an existing output pair.

The [source manifest](corpus/sdrangel.json) records the 15 examples and their
published parameters. This catalog does not mean all 15 protocols are decoded.
A network-dependent smoke test downloads bounded prefixes of the first IQ ZIP
member, rather than fetching hundreds of megabytes per recording:

```bash
python scripts/sdrangel_corpus.py --name adsb --name rtty --name radar
```

The script exports complete local SigMF excerpts and records URLs, member names,
excerpt hashes and measurements under `corpus-cache/`. Normal imports still
reject truncated WAV files; only this explicit excerpt pipeline allows a partial
source WAV. A partial ZIP does not provide whole-archive integrity validation.
No original IQ is committed or uploaded as a CI artifact; redistribution rights
have not been established. External availability and file changes can affect
this separate real-data CI job.

## Live RTL-SDR

Install the RTL-SDR utilities and drivers appropriate for your operating system,
connect your receiver and start a receive-only TCP source on the same machine:

```bash
rtl_tcp -a 127.0.0.1 -p 1234
```

In **SDR en direct**, choose the RF center frequency, source sample rate and TCP
port, then connect. Tuning and sample rate are acquisition settings; modulation,
filters and decimation do not need to be configured. The adapter requests
automatic tuner gain. Hardware frequency coverage depends on the receiver.

Live rates offered: 256 kS/s, 1.024, 2.048 and 2.4 MS/s. For ADS-B, select
**1090 MHz** with at least **2 MS/s**, using a suitable receiver and antenna.

The spectrum is polled approximately four times per second while decoding runs
on independent snapshots of the latest **up to four seconds**, capped at
8 million samples (3.906 s at 2.048 MS/s, 3.333 s at 2.4 MS/s). When enabled,
automatic analysis waits for half a window of new received samples after the
last successful analysis, targeting 50% overlap (a 2 s step at the lower rates).
The UI shows this target alongside the retained duration and limit;
reports preserve the source interval and window limits. CPU speed can reduce the cadence. This is a
live analysis preview, **not guaranteed lossless continuous packet decoding**.
There can be gaps between analyzed windows. The UI waterfall also represents
sampled windows, not every received sample.

The longer receive window can retain AX.25 frames longer than one second;
a quantized synthetic rtl_tcp wire test and Chromium exercise this case.
An overlapping window also recovers a synthetic frame cut by two adjacent
disjoint windows. Actual processing speed can prevent the target overlap.
This does not establish lossless reception or a hardware SDR benchmark.
See [live window bounds and validation](docs/LIVE_WINDOWS.md).

Live FM/AFSK AX.25 reception also keeps a bounded, memory-only history of up to
128 event estimates across snapshots. Overlapping observations merge using full
frame bytes, source timing and channel proximity; separated retransmissions stay
distinct. The UI retains these results when the latest window has no packet,
with JSON, full-frame binary and chronological KISS downloads. Receiver restart
clears the history. This does not reconstruct AX.25 connection state.

To keep an AX.25 history after closing IQScope, download its JSON and reopen it
through the **Historique** tab. Archived frame FCS and address/control layouts
are checked again; derived fields are rebuilt from bytes. This read-only view
offers JSON, binary and KISS downloads without modifying the live history.
Timing and RF settings remain archive declarations. See [saved AX.25 histories](docs/AX25_ARCHIVES.md).

`rtl_tcp` does not supply hardware sample timestamps, overflow counters or tuning
readback. Received sample counts cannot prove that no upstream data was lost.
Frequency and rate in this first adapter are requested settings. There is no
frequency scanning, recording button, SoapySDR adapter or other SDR support yet.

The rtl_tcp wire contract is tested with simulated data. A physical receiver has
not been tested in this development environment.

## Implemented decoder scope

| Decoder | Result | Limits |
|---|---|---|
| FM | Mono WAV candidate, 75 microsecond de-emphasis | Heuristic selection; no broadcast identification, stereo, RDS or speech validation |
| AM | Envelope-demodulated WAV candidate | Carrier-present AM only; OOK/fading can also produce candidates |
| CW / Morse | Automatic carrier, speed and A–Z / 0–9 text candidates | Stationary on-off keying, 5–50 WPM, standard spacing; timing only, no checksum |
| RTTY / ITA2 | Text candidates, raw character codes, automatic common baud rates/tones/polarity | Direct IQ at 1–12 kS/s or bounded stationary-channel search up to 2.4 MS/s, 5-bit LSB-first with at least 1.5 stop bits; framing only, no checksum |
| Mode S / ADS-B | DF17/DF18 CRC-24 packets, address/type and barometric altitude; callsign, TC19 velocities and global airborne CPR position for DF17 and DF18 CF0/1 | Clean captures >=2 MS/s; TC9–18 even/odd pairs within 10 seconds in one analysis; no surface/local CPR, general Mode S parity overlays, collisions or bit-error correction |
| AIS / GMSK | CRC-checked frames, declared MMSI, Class A/B and long-range positions, selected static fields; JSON and byte exports | 24 kS/s–2.4 MS/s; 9600 baud, four channels, ten seconds, strict training/HDLC/FCS; no collision recovery, slot/vessel state or authentication |
| NOAA APT | Automatic FM/AM image strips, A/B sync and clock evidence, full/channel PNG and numeric pixel exports | 48 kS/s–2.4 MS/s; two channels, twenty seconds, forty lines; uncalibrated intensity, no CRC, satellite identity, temperature or geolocation; [scope](docs/APT.md) |
| FM / RDS | Four-block CRC-checked groups, declared PI, PS names and partial RadioText, JSON/received-bit exports and scan events | 192 kS/s–4 MS/s; two channels, ten seconds/eight million samples, 128 groups; no correction, authentication, cross-window text or full RDS/RDS2 applications; [scope](docs/RDS.md) |
| SITOR-B / NAVTEX | Automatic FSK/CCIR 476, repeated-copy evidence, partial/complete NAVTEX framing, text and received-code exports | 100 baud/170 Hz; four channel hypotheses, forty seconds/eight million samples; no CRC/authentication or ARQ; conflicting copies remain erasures, no cross-window text assembly; [scope](docs/NAVTEX.md) |
| RS41 prototype | GFSK, block payload CRCs, declared ID/counter, legacy GNSS position/velocity and raw measurement counts; binary/JSON and scan events | Original IQ: 9 complete frames matching the independent RF decoder byte for byte; 320/518 bytes, no RS parity checking/correction, calibrated weather, UTC or authentication; [scope](docs/RS41.md) |
| POCSAG | Capcodes, numeric messages and basic IA5 text from automatic 2-FSK candidates or demodulated receiver audio; JSON export | 512/1200/2400 baud, exact batch sync and BCH/parity checks; at most two corrected bits over the complete message, received words retained; synthetic IQ plus eight laboratory audio captures; no cross-analysis state |
| NBFM / AFSK1200 / AX.25 | Automatic IQ channel/FM/AFSK reception, CRC-valid UI plus I/S/U inspection, binary and KISS file exports | 20 kS/s–2.4 MS/s, eight channels, bounded 20 s; I-mode/application candidates remain unresolved without connection state; one pinned original-IQ reference |

The capability registry distinguishes analog interpretations from validated
packet integrity. A CRC does **not** authenticate a transmitter. For DF18, the
address is not automatically labeled as an ICAO identity.

[POCSAG paging](docs/POCSAG.md) is also tried automatically on recovered 2-FSK
bits, for both polarities. The UI displays capcodes, numeric strings with leading
zeros preserved, and standard function-3 IA5 text; raw words and content are
downloadable as JSON. BCH(31,21) and even parity are checked after at most two
corrected bits over a complete message, including its terminator. Raw received
words, decoded words and changed bit positions are exported separately; the UI
labels repairs. Setting `max_corrected_bits=0` on the parser selects strict checks.
These messages have their own section and do not increase the CRC frame counter.
Receiver-audio import also tries POCSAG automatically on demodulated FM levels.
Eight pinned RadioLib/GQRX laboratory WAV recordings each yield a checked message
through the normal import path. Their source filtering/trimming and observed
shorter messages are documented; original RF IQ and a live paging network have
not been validated by this audio corpus. Run `python scripts/pocsag_radio_reference.py`
to reproduce the SHA-256-checked regression and JSON provenance.

Stationary spectral detection can miss short bursts and merge close emissions.
ADS-B uses a separate envelope packet search over the source, so a packet need
not appear as an isolated stationary band. Decoder effort is bounded by at most
12 audio-band trials, 2,000 ADS-B candidates and 100 recovered packets per window.
Deferred bands and exhausted packet-search budgets are exposed in the report.

Many remaining families in the specifications are **planned, not implemented**.
The sections below describe the partial LoRa and other implemented extensions.
The current registry is an explicit list of bounded capabilities;
a general third-party plugin loader and search engine remain future work.

## Command-line analysis

```bash
iqscope demo --out demo
iqscope analyze recording.sigmf-meta --out results
iqscope analyze recording.cf32 --sample-rate 2400000 --seconds 10 --out results
iqscope decoders
```

Outputs: `report.json` (schema 0.2), `spectrum.csv` and candidate WAV files.
The report includes spectrum, sampled waterfall, band measurements, decoder
trials, recovered packet bytes, checks and limitations. Existing schema 0.1
consumers must account for the new wideband trials and fields.

The demo IQ is generated locally; it is not an Internet recording. ADS-B tests
use a widely published example frame `8D40621D58C382D690C8AC2863A7`, independently
encoded as a test waveform. It decodes to address `40621D` and altitude 38,000 ft.
That validates the implemented test conditions, not arbitrary off-air reception.
The first real SDRangel check recovered four CRC-valid packets; see the
[dated validation report](docs/VALIDATION_SDRANGEL.md) for scope and search-budget limits.
A separate SDRangel real-data CI job now checks real imports and requires at least
one CRC-valid ADS-B packet. This is a smoke test, not yet a frozen, fully annotated
regression corpus. RTTY now also requires a framing-consistent text candidate. Radar tests import and analysis only.

## Tests and CI

```bash
python -m pip install '.[test]'
python -m unittest discover -s tests -v
```

Tests cover analog tone recovery, packet reference and CRC rejection, resampling,
noise, chunk boundaries, repeated packets, search budgets, SigMF/raw import,
HTTP jobs and artifacts, and simulated rtl_tcp input. HTTP tests run through an
in-process ASGI transport without opening network sockets.

GitHub Actions installs the package, runs the tests and CLI demo on Python 3.10,
3.12 and 3.13. A separate browser job launches Chromium, exercises the demo and
file upload, checks the mobile layout and saves desktop/mobile screenshots and failure evidence.
Browser tests require `pip install playwright` and `playwright install chromium`.

The local development sandbox blocks HTTP socket binding and Chromium startup;
local API verification therefore uses ASGI. Browser and physical SDR verification
must be distinguished from the in-process tests in release reports.

## Further work

- Block-based input and multi-resolution burst detection.
- Broader decoders and bounded competing hypotheses.
- Real public IQ corpus with provenance, licensing and expected outputs.
- Loss-aware streaming decoder state, scanning and more SDR adapters.
- Persistent results, cancellation and richer signal selection.

See [technical specifications](docs/SPECIFICATIONS_TECHNIQUES.md) and
[community-reversed and unusual protocols](docs/PROTOCOLES_NON_DOCUMENTES.md).

## Additional research corpus

The [imec/UGent sub-GHz corpus](docs/DATASET_IMEC_SUBGHZ.md) is now cataloged
for future technology-recognition evaluation (LoRa, Sigfox, SUN-FSK/SUN-OFDM,
IEEE 802.11ah and noise). Its identity and authors documentation are verified;
its shared files have not yet been inspected or imported. This is not another
validated decoder dataset. The authors report CC BY-NC-SA 4.0 licensing.

## Dataset catalog and Panoradio HF windows

The interface now includes **Explorer les jeux de données**, a catalog of 17
sources with explicit integration status. It opens source documentation; it does
not download all datasets or imply that their protocols are supported.

```bash
iqscope datasets
iqscope dataset-import panoradio_hf dataset_panoradio_hf.npy --record 0 --out hf-window
iqscope analyze hf-window.sigmf-meta --out hf-results
```

Panoradio uses independent 2,048-sample complex windows at 6 kS/s. The importer
reads the selected row through a memory map, exports one SigMF pair and a
`.provenance.json` file, and refuses to overwrite existing output. It never
concatenates rows or infers the class label from row order. Complex128 source
values are converted to complex64; the original dtype and output hash are kept.
Object arrays, pickle, real-valued feature arrays and incompatible shapes are
rejected. Choosing the dataset preset does not prove a local file's origin.

To test the public first window without downloading the 5+ GB array:

```bash
python scripts/panoradio_smoke.py
```

This bounded network check reads at most 64 KiB from the start, checks the NPY
header, exports one complete independent window and runs analysis. It does not
validate a class prediction, a decoded message, the tags CSV or the full source
file. The exported pair can be opened through the ordinary SigMF UI.

See [dataset catalog and integration scope](docs/DATASET_CATALOG.md). TorchSig,
NIST, GNSS and the other catalog entries still require their own adapters or
validation; they are not silently treated as supported decoder inputs.

## Analog FPV video dataset

[Zenodo 19870020](https://zenodo.org/records/19870020) is now cataloged separately
from drone fingerprinting datasets. It contains analog-video IQ sweeps and
experiment-level TX on/off annotations. The annotation reader preserves unknown
rate/frequency units and does not treat TX-off experiments as pure noise.

```bash
iqscope dataset-annotations fpv_analog iq_recording_meta.csv
python scripts/fpv_metadata_probe.py
```

The network probe reads the CSV and an internal ZIP metadata member using bounded
HTTP ranges; it does not extract IQ or reconstruct video. See the
[FPV dataset integration notes](docs/DATASET_FPV_ANALOG.md).

## RTTY text candidates

The receiver searches 45.45, 50, 75 and 100 baud, tone pairs near common shifts,
and both frequency polarities. Low-bandwidth IQ is decoded directly; wider IQ
(up to 2.4 MS/s) is searched for stationary tone pairs, mixed and filtered
automatically to narrowband channels.
There is no manual filter, baud-rate or mark/space setting for these trials.
It checks asynchronous start/data/stop timing, recovers 5-bit codes and applies
international ITA2 letters/figures shifts. The initial shift state is assumed
letters until a shift code is observed.

Results appear as **texte candidat, sans CRC** in the UI and as a wideband trial
in the JSON report. The top text is exported as `rtty-candidate.txt`; alternatives
and their timing/framing evidence are kept in JSON. It is not counted as a
CRC-valid packet or authenticated content. Noise and malformed signals should
lead to abstention, but framing alone cannot eliminate all false interpretations.

The wideband search examines at most 96 strong spectral peaks and eight separated
channel centers. The report records examined channels and deferred centers; this
is not an exhaustive search. Overlapping channels, bursts, hopping, national
alphabets and fading/collisions remain limitations.
The bounded analysis covers at most 12 seconds. Existing recorded RTTY at 2 kS/s
is part of the real-data CI test; known text fixtures independently exercise the
character codes, shifts, rates and inversion. A two-channel synthetic fixture
includes a stronger unrelated carrier. The real SDRangel excerpt is also
resampled and frequency-translated in CI to exercise the wideband chain; this
is a transformed recording, not an independent wideband RF capture.


## CW / Morse text candidates

IQScope searches up to six stationary carrier peaks, filters each channel and
fits dot/dash and spacing durations automatically (5–50 words/minute). Supported
characters are A–Z and 0–9 with standard 1/3/7-unit spacing. Both narrowband IQ
and bounded wideband input up to 2.4 MS/s are supported. The report records the
frequency, estimated speed, raw Morse groups and timing error; the UI displays
candidate text and `cw-candidate.txt` exports the top result.

This is timing evidence, not a checksum or authenticated content. Noise and
continuous carriers are tested for abstention. Short or truncated messages,
manual timing, Farnsworth spacing, fading, overlapping signals, hopping and
punctuation/prosigns may fail. At most the first 20 seconds are searched; source
imports or live snapshots can be shorter. Search budgets are included in JSON.
Validation currently uses independently specified synthetic Morse references
at several speeds and a wideband interferer fixture. The UDXF FDC receiver-audio
excerpt also yields unverified CW candidates; see the audio validation notes.


## Generic 2-FSK candidate bits

A first generic binary-FSK receiver estimates two frequency levels and symbol
rate without a supplied baud rate. It supports a **single stationary complex IQ
channel at 1–96 kS/s**, 20 baud to sample_rate/8 (capped at 9600). IQScope
also searches wider IQ up to 2.4 MS/s using the shared stationary spectral
detector. At most eight detected bands of width <=24 kHz are mixed, filtered and
resampled automatically. Per-channel sample rate limits the baud range. Weak,
merged, overlapping or hopping signals can be missed; the search is not exhaustive.

The report contains candidate bits, tone frequencies, clock residual and the
first recovered symbol's timestamp. `fsk-bits.txt` exports ASCII 0/1;
`fsk-packed.bin` packs the same bits MSB-first, with zero padding in the final
byte. The report records the exact bit count and padding. Byte alignment is
arbitrary and **high tone = 1 is only a convention**; inverse polarity is equally
possible. No framing, CRC, protocol or payload interpretation is inferred.

Analysis is limited to 12 seconds and 100000 output bits. Clock fitting uses at
most the first 512 inter-transition intervals, followed by a whole-window timing
check. Integer rate aliases remain possible for repetitive data. GFSK, MSK,
GMSK, M-FSK, bursts, collisions and clock drift are outside this first scope.
Synthetic references check bit-exact recovery at 50/137/300/1200 baud, fractional
sample alignment, both polarities and abstention on noise/carrier/4-FSK. A two-channel wideband reference includes a stronger unmodulated interferer,
checks bit-exact recovery, absolute frequencies and separate exports. A real
recorded generic-FSK corpus has not yet been validated.


When several generic-FSK candidates are recovered, each has its own `channel`
and `artifacts` entries. The first export keeps `fsk-bits.txt` / `fsk-packed.bin`;
subsequent candidates use `fsk-2-bits.txt`, `fsk-2-packed.bin`, etc. Tone frequencies
are offsets from the original IQ center, and symbol timestamps include channel
filter trimming. The UI displays frequency and separate downloads for each
candidate, plus examined/deferred/excluded channel counts for band searches.


## Generic 4-FSK candidate symbols

The first 4-FSK receiver fits four equally spaced stationary frequency levels
and a common symbol clock automatically. It accepts a single IQ channel at
1–96 kS/s or uses the bounded wideband spectral-band search up to 2.4 MS/s.
Rate limits remain 20 baud to channel_rate/8 (capped at 9600). All four tones
must be sufficiently represented; shaped FSK, clock drift, bursts, collisions
and unknown spacing patterns are outside this first scope.

Symbols **0,1,2,3 are only ranks in ascending frequency order**. The true protocol
mapping may be Gray-coded, reversed or another permutation. `fsk4-symbols.txt`
is the primary export. `fsk4-bits.txt` and `fsk4-packed.bin` use an explicitly
arbitrary natural-binary convention 00/01/10/11, MSB-first with zero padding;
JSON records the symbol/bit counts and padding. This does not establish framing,
CRC, protocol identity or payload meaning. Initial/final partial symbols are
omitted, and repetitive data can leave symbol-rate aliases unresolved.

Search budgets are eight spectral bands, twelve seconds and 100000 convention
bits (50000 symbols). Fitting uses at most 512 inter-transition intervals with
a subsequent whole-window timing check. Each wideband candidate retains its
frequency, timing origin and separate exports. Validation uses independent
synthetic symbol sequences at 50/137/300/1200 baud, two simultaneous wideband
channels and a stronger carrier. Real recorded 4-FSK has not yet been validated.


## AX.25 UI frames from recovered 2-FSK bits

A bounded HDLC receiver now tries NRZI (independent of tone polarity), direct
NRZ and inverted NRZ on each generic 2-FSK candidate. It locates flags, removes
bit stuffing, checks the CRC-16/X-25 FCS (little-endian on air), and validates
AX.25 UI address/control fields. Only accepted frames enter the CRC packet
counter. The UI and JSON expose source/destination callsigns and SSIDs, path,
PID, payload hex, line coding, channel and timestamp. PID 0xf0 also gets a safe
UTF-8 text interpretation. Supported APRS uncompressed/base-91 position-report fields
also receive bounded syntax interpretation; see [APRS scope](docs/APRS.md).

Scope: UI frames only, two to ten address fields, up to 256 information octets.
Search budgets are 128 accepted frames and 2000 flag pairs across all candidate
streams. FCS failures are rejected without bit correction. A valid FCS and
address structure do not authenticate a sender. Truncated frames, upstream
clock/rate errors and inter-window gaps can cause missed packets.

The separate [IQ FM/AFSK frontend](docs/AX25_FM_IQ.md) adds automatic FM
discrimination and bounded I/S/U inspection. This direct-bit path stays UI-only.
G3RUH-over-FSK, link-session reassembly and KISS output remain outside scope. The BPSK path
supports G3RUH descrambling. APRS coverage is limited to uncompressed/base-91
station and named-point positions, partial timestamps, course/speed and altitude. Compressed
radio range and GPS fix status are received declarations, not measurements.
Point objects/items preserve their names and live/withdrawn declarations;
withdrawals expose no active point and do not delete other reports.
Classic APRS `T#` telemetry exports five raw unsigned 8-bit channels, eight
wire bits and numeric/MIC sequence fields. Eligible earlier self-addressed
`PARM/UNIT/EQNS/BITS` definitions add declared names, units, polynomial values
and bit-label matches, with per-definition provenance. Association stays within
one source/SSID, frontend and channel in the current trial, with a 600-second
age limit. Raw data is preserved; unit labels are not converted implicitly.
Station-position comments also support one base-91 telemetry block: one to
five raw values in 0–8280, optional eight-bit bank and a sequence counter.
Position and telemetry share one CRC-valid frame. Missing channels remain
absent, B1 is decoded from the word's least significant bit, and higher bits
are retained without creating extra inputs. Eligible definitions use the same
causal policy. See [APRS scope and limits](docs/APRS.md).
The initial end-to-end tests use synthetic continuous direct-2-FSK recordings,
NRZI with both polarities, independent FCS generation, stuffed payloads,
corrupted FCS, truncation, random bits and bounded search. The BPSK path also has
[receiver-audio satellite references](docs/PSK_RADIO.md). APRS interpretation
has published syntax examples and synthetic receiver fixtures, plus one
[independent recorded ISS status packet](docs/APRS_RADIO.md) checked byte for
byte against published packet bits through automatic WAV import, CRC checks,
JSON export and the browser interface. The decoded clip is 0.79825 seconds;
receiver-audio import accepts files of at least 0.2 seconds without padding.
A [Pico hardware sound-card reference](docs/APRS_PICO.md) checks three recorded
compressed-position/altitude packets against a published transmitter profile.
Their measured clocks are about 1194.85 baud relative to the audio sample rate;
automatic transition-clock fits recover the packets that fixed 1200-baud
sampling missed. The Pico reference is an analog laboratory recording;
off-air APRS positions/telemetry remain unvalidated. The separate
[original-IQ FM reference](docs/AX25_FM_IQ.md) checks five AX.25 link frames
with unresolved I-mode application interpretations.

The AX.25 synthetic IQ checks exercise direct 1200-baud NRZI and a translated
300-baud wideband channel. The shared detector can merge sidelobes into bands
wider than the 24-kHz generic-FSK eligibility limit, including for some low-baud
signals; those bands are reported as excluded. This remains a coverage limit,
not evidence that AX.25 is absent.


## UDXF receiver-audio references

[UDXF Collection 4](https://www.udxf.nl/uc4.html) is cataloged separately as
**receiver audio**, not RF IQ. Selected MP3 links and unverified source labels
are in `corpus/udxf_uc4.json`; see [the inspection notes](docs/DATASET_UDXF_UC4.md).
The optional probe needs `ffmpeg` on PATH:

```bash
python scripts/udxf_audio_probe.py
```

It downloads bounded prefixes and decodes at most 20 seconds per entry, then
tries the existing CW receiver on analytic audio. It stores provenance and any
unverified text candidates, never claims the analytic audio is original IQ, and
supports the same bounded decoder as the explicit receiver-audio mode in the UI. CI uploads reports
only. No new military protocol decoder is implied by this catalog addition.

First real-audio probe: three MP3 excerpts decoded successfully. The FDC excerpt
produced CW candidates containing `DE FDC FDC FDC AR` around 24 WPM; initial
characters differ between hypotheses and remain uncertain. VTK and Link-11
excerpts produced no consistent CW candidate. See the linked inspection notes
for the verified CI run and hashes. This is candidate recovery without a checksum
or independent transcript, not validated military protocol decoding.


## MP3 / WAV receiver audio in the UI

Install `ffmpeg` on PATH, run `iqscope serve`, and select **Audio de récepteur**
in the File panel. Choose MP3 or WAV and 1–20 seconds. The server mixes to mono,
resamples to 8 kHz, and runs **CW timing, RTTY/ITA2 framing, and AFSK1200 AX.25 UI trials**. Results include audio
playback, an audio-frequency spectrum/waterfall, candidate Morse/RTTY text and JSON.
There is no RF center frequency, RF-band discovery, speech recognition or new
military-protocol support in this mode. IQ mode still rejects MP3 and mono WAV.

API: submit an upload with `input_kind: "audio"` and no SigMF sidecar. Reports
use `source_kind: "receiver_audio"`, `frequency_reference: "audio_hz"`, null
`center_frequency_hz` and `audio_frequency_hz` fields for candidate channels. The first requested
seconds are bounded; the total source duration is not measured. Missing ffmpeg
returns an actionable error. Browser CI covers MP3 upload, CW text, audio
playback artifact and audio/RF labeling; the real UDXF probe exercises the same
importer separately from original-RF-IQ validation.


RTTY audio trials automatically search common shifts, 45.45/50/75/100 baud and
both polarities. They inspect at most the first 12 seconds even when 20 seconds
of audio are imported; the report/UI expose this shorter decoder budget. ITA2
letters/figures and raw codes remain available, and `rtty-candidate.txt` exports
the top text without converting CR/LF. Frequencies refer to the audio, not RF;
tone polarity can be reversed by receiver sideband settings. There is no CRC,
independently verified transcript or automatic protocol identity guarantee.

Tests cover receiver-audio WAV in both polarities, letters/figures, MP3 browser
upload, text download and the per-decoder duration limit. CI also attempts a
frequency-translated, real-valued audio version of the SDRangel RTTY IQ excerpt;
that is a transformed recording, not a separate off-air audio acquisition.


## VKSDR IQ WAV recordings

[VKSDR](https://vksdr.com/iq/) provides five IQ WAV references selected in
`corpus/vksdr.json`. The bounded probe downloads at most 2 MiB per recording,
reads at most one second, exports a complete SigMF excerpt and checks its exact
round-trip before analysis. It retains header RF metadata separately from
filename hints; filenames alone are not promoted to verified center frequencies.

```bash
python scripts/vksdr_corpus.py
python scripts/vksdr_corpus.py --name uhf_fo
```

See [the VKSDR notes](docs/DATASET_VKSDR.md). This checks import and existing
analysis; it adds no NOAA PDS, LRIT image extraction or military payload decoder.
CI uploads reports only. Source recordings remain outside Git and CI artifacts.


VKSDR is also available from **Explorer les jeux de données** in the UI. Each
of the five recording cards offers a bounded import-and-analyze button. Opening
the catalog uses packaged metadata only; clicking a recording downloads at most
2 MiB on the server and analyzes at most one second. The result offers complete
SigMF data/metadata and provenance downloads. It never substitutes filename RF
hints for unknown header metadata or claims that the advertised protocol decoded.
Only fixed recording IDs and the HTTPS VKSDR bucket are accepted, including
redirects. Download errors appear as failed jobs. This uses the same importer
as the real-corpus CI probe; no full WAV download or remote arbitrary URL input
is provided.


## AFSK1200 audio to AX.25 UI

Receiver-audio mode also tests nominal-1200-baud AFSK with 1200/2200-Hz tones.
A noncoherent two-tone receiver fits up to 16 transition clocks within ±3% of
1200 baud, with a timing-residual gate, and retains 32 nominal sampling phases.
Each hypothesis reuses HDLC,
NRZI/NRZ, bit-unstuffing, CRC-16/X-25 and AX.25 UI structure checks. Only accepted
frames enter the CRC counter. Phase copies of the same frame at the same time
are deduplicated; repeated transmissions at distinct times are retained.
Fitted clocks and residuals are exported with each accepted frame; the original
128-frame/6000-flag-pair limits are shared by both timing paths. Clock fitting
does not correct bits or relax FCS checks. See [timing and recorded evidence](docs/APRS_PICO.md).

The UI displays callsigns/SSIDs, path, PID and payload, with frequencies labeled
as audio. `ax25-frames.json` exports accepted frames. PID 0xf0 text is decoded
as safe UTF-8. Supported uncompressed/base-91 APRS position reports also expose numeric
coordinates, optional course/speed, altitude and partial timestamp components
in the UI and JSON. Ambiguous/null positions never yield point coordinates;
Objects/items identify the named point separately from the reporting station;
withdrawals never become active coordinates. Classic `T#` telemetry exposes
raw analog values and wire bits, plus eligible declared definitions and their
causal provenance. Station-comment base-91 telemetry is also supported for
normal/compressed positions. Mic-E, area geometry and extended decimal `T#`
formats remain outside this profile.
See [APRS details and limitations](docs/APRS.md).
A valid CRC does not authenticate an emitter or verify its reported position.
This receiver-audio mode stays UI-only. Original-IQ FM reception and I/S/U
inspection use the [separate RF frontend](docs/AX25_FM_IQ.md). No session
reconstruction, G3RUH-over-AFSK, speech transcription or general AFSK classifier is added.

Limits: first 20 seconds, 32 phases plus 16 clock fits, 6000 total flag-pair attempts and 128 unique
frames. There is no tone-frequency estimation or continuous clock tracking. Tests use synthetic NRZI audio
with both tone polarities, fractional timing, 8/44.1-kHz input, corrupted FCS,
noise, unkeyed tone and phase deduplication. WAV and a 24-kHz/64-kbit/s MP3 fixture
exercise import, UI and export. Aggressively compressed MP3 can destroy valid
packets; WAV is preferable for protocol validation. Recorded ISS receiver audio
and Pico laboratory audio have independent expected payloads. The separate
original-IQ reference recovers five AX.25 link frames, with development
regression oracles rather than author-published golden packets.


The browser releases its temporary upload after a completed or failed analysis;
job results and exported artifacts remain available. API clients can use
`DELETE /api/uploads/{id}` when no analysis is active. The eight-upload quota
remains in force for retained source uploads; sequential browser analyses no
longer accumulate those sources. SDRangel corpus downloads explicitly request
the ZIP beginning and identity encoding, and retry a failed prefix parse once.
Each attempt keeps the original byte/parser limits and pinned excerpt hashes.


CI reuses the already imported and pinned SDRangel RTTY excerpt for its derived
audio check (`python scripts/rtty_audio_smoke.py --reuse-source-root corpus-cache`)
instead of downloading the same ZIP again in the independent UDXF job.


## imec real LTE / Wi-Fi / DVB-T corpus

The share `qrJCWgzQaGPfHPr` is identified by its authors' repository as a distinct
real over-air technology-recognition corpus, separate from the existing sub-GHz
share. Its documented default rate is 1 MS/s unless filenames state otherwise.
The public MATLAB example reads interleaved signed int16, I then Q, but leaves
endianness implicit. A bounded prefix has since been inspected; conversion candidates are available
but no physical-layout validation or content decoder is claimed. See [the source and metadata-probe notes](docs/DATASET_IMEC_LTE_WIFI_DVBT.md).
The catalog keeps the declared CC BY-NC-SA 4.0 license and potential RadioPile
overlap explicit. The public-share probe now accepts a validated share token and
supports the modern public DAV endpoint/header as well as the legacy route.


The local candidate converter is now available:

```bash
iqscope dataset-import imec_lte_wifi_dvbt recording.bin --out excerpt
```

It reads at most 256 KiB and exports both `ci16_le` and `ci16_be` SigMF
interpretations with identical source bytes. Neither endian is selected as
correct. Rate conventions and unknown original header layout remain explicit;
filename RF hints are not promoted to verified capture frequencies. The normal
analyzer and UI preserve this uncertainty from the generated metadata. The CI
prefix probe explores at most three public directories in one known location,
downloads one bounded prefix and checks byte-exact conversion for both variants.
This does not establish an independently verified physical format or decode LTE,
Wi-Fi or DVB-T payloads.


First real-prefix observation: 256 KiB from
`wf10Msps_g30_rabot_f5240MHz_r1.bin`, 65,536 candidate complex samples at the
filename-indicated 10 MS/s (6.5536 ms). Both byte-order interpretations round-trip
exactly; physical layout and byte order remain unresolved. The catalog reports
candidate conversion, not verified RF format or Wi-Fi recognition. See the
imec notes for the checked run, source URL, size and hash.


## Cyclic-prefix repetition evidence

IQ analysis now tests a bounded model of periodic guard repetition compatible
with OFDM. It averages complex lag products by candidate symbol phase, compares
the guard interval with its background, checks both halves of the observation,
and excludes spectrally concentrated tones. It estimates useful/guard lengths
and nominal durations; **it does not identify Wi-Fi, LTE or DVB-T, recover FFT
bins or bits, verify CRCs, or interpret payloads**. Other block waveforms with
repeated guards can give the same evidence.

Search limits: at most 262144 complex samples in total, distributed across up to three non-overlapping windows of at most 131072
samples, useful lengths 16–2048 in powers of two, guards 1/4, 1/8, 1/16 or 1/32
(minimum two samples), and at least 32 symbols per trial. Short bursts, overlapping
channels, clock drift, noninteger resampling, other guards and channel offsets
can be missed. The detector searches the input directly without channelization.
Timing in seconds depends on the supplied sample rate; filename-derived rates
and unverified byte-order hypotheses remain unverified.

Results appear in the UI as structural candidates and in `ofdm-candidates.json`.
They do not increment the CRC packet counter. Synthetic tests exercise several
length/guard pairs, arbitrary acquisition offset, CFO, noise and multipath, plus
abstention on noise, colored noise, a carrier and binary FSK. The imec prefix
probe records the candidates separately for each endian without selecting one.


## Iraq RF handcrafted feature tables

[Mendeley v2zmysy94r v1](https://data.mendeley.com/datasets/v2zmysy94r/1) is cataloged
as **derived feature tables**, not raw IQ. Its published metadata describes
24.8 million feature-window rows, 84 columns and 297 source recordings; the
large compressed feature tables are not downloaded by the probe. The dataset
license is CC BY 4.0. See [the source notes](docs/DATASET_IRAQ_RF_FEATURES.md)
for the small supporting files and related raw-IQ lineage. No waveform importer,
radio decoder or prediction model is added for these CSV features.

### LoRa-compatible preamble evidence

Automatic centered-channel CSS preamble search is available for BW125/250/500 kHz
and SF7–12, with both chirp directions. Candidate parameters and repeated-chirp
evidence appear in the UI and JSON. A conventional sync-word hypothesis may be reported after opposite chirps.
A matching final quarter chirp enables at most 64 raw CSS symbol candidates,
with explicit stop reasons; these values are not bytes.
A candidate explicit header reports its announced length, coding rate and CRC
flag after a five-bit check. Explicit CR4/5–4/8 SF7–10 payloads can be decoded,
dewhitened and checked against the LoRa PHY CRC16. CRC-valid bytes appear in the
UI and binary export; other outputs remain candidates. Validation includes synthetic transmitter vectors and six exact packet decodes among six LoRaIQ
SF7/CR4/5 recordings, compared with annotated bytes and payload CRC.
See [independent radio validation and its limits](docs/LORA_REAL_VALIDATION.md). No LoRaWAN parsing,
decryption or sender authentication is performed.
See [scope, budgets and validation](docs/LORA_PREAMBLE.md).

LoRa file searches use up to eight automatically selected one-second windows.
Reports expose coverage per BW/SF and file-relative timestamps; the UI warns
when periods remain unexamined. Repeated CRC-valid payloads at distinct times
are preserved as separate frames. This bounded search can still miss packets.

Earlier temporal-search validation found nine annotation-exact frames across those same six
LoRaIQ files, including late emissions. The original six-target score was 4/6;
additional emissions do not count as independent captures. Matching requires a
unique annotated time interval before comparing bytes.

The noise-aware matched-peak fallback now recovers the fifth original target:
`0000002` at annotated SNR 3.7885 dB, with exact bytes and valid CRC. That earlier
local validation produced 5/6 original targets and 11 annotation-exact emissions across
the same six files; one further CRC-valid emission lacks an annotation in the
bounded CSV prefix. See the historical reports and current validation details.

Current local validation recovers all **6/6 original LoRaIQ targets** and 13
annotation-exact emissions across the same six recordings (one further emission
is CRC-valid without an annotation in the available prefix). The weakest target
uses one boundary inferred from the sync word: its final quarter chirp remains
unconfirmed, explicitly flagged in the UI, frame and JSON. These development
recordings do not establish general sensitivity or held-out performance.

A frozen-decoder first pass on four previously unused LoRaIQ sessions recovers
**3/4 exact references**, including two SF10/BW250 binary payloads with verified
19-byte exports. The −8.8 dB SF7 target remains a miss. See
[selection, integrity checks and limitations](docs/LORA_UNUSED_SESSIONS.md).

A separate [research-only soft-erasure probe](docs/LORA_SOFT_RESEARCH.md) recovers
the weak target with exact annotated bytes and CRC after bypassing front-end
confidence gates. It ranks parity erasure hypotheses by spectral evidence before
checking CRC. The guarded variant is available through the opt-in experimental IQ-file mode; the standard score stays 3/4.

For IQ files, enable **LoRa expérimental** in the UI, or pass
`--experimental-lora` to `iqscope analyze`. The checkbox defaults to off and
the report marks experimental frames. See [usage and limits](docs/LORA_EXPERIMENTAL_UI.md).

The SDR tab also offers **LoRa expérimental pour les fenêtres SDR**. It is
independent of the file option and defaults to off. Live reports remain
independent latest-window snapshots, with their source sample offset; this
does not provide lossless continuous packet decoding.

Live analysis now skips unchanged snapshots in the same mode. Reports carry a
receiver-session ID and exclusive sample bounds; the UI shows overlap or
received samples left unexamined between adjacent analyses. These counters
do not measure hardware drops and do not imply continuous decoding.

The SDR panel retains a bounded LoRa CRC history: up to 128 estimated events,
with the latest 12 shown, observation counts and binary/JSON downloads.
Grouping across overlapping windows is heuristic; identical bytes at distinct
times remain separate. History resets with the receiver session and is not
a persistent or lossless archive.

Les capteurs OOK/FSK peuvent utiliser automatiquement un **rtl_433 externe facultatif**, avec essais sur des canaux détectés, valeurs numériques dans l’interface et export JSON. Références réelles vérifiées : Fineoffset WH2 (OOK) et WH25 (FSK) ; l’intégrité annoncée par rtl_433 reste explicitement externe. Voir [installation, fonctionnement et limites](docs/RTL433.md).

La première chaîne **BPSK/QPSK automatique** fournit une constellation et des symboles/bits candidats exportables. Elle traite les impulsions rectangulaires et des essais de filtres RRC, avec synchronisation automatique, et reste validée sur références synthétiques ; les symboles seuls restent sans CRC. Le chemin BPSK G3RUH/AX.25 UI vérifie désormais des trames radio et exporte leurs charges utiles. Voir [fonctionnement et limites PSK](docs/PSK.md).

Une [référence radio PW-Sat2](docs/PSK_RADIO.md) fournit quatre trames AX.25 UI à CRC valide, correspondant à trois charges utiles distinctes de 180 et 230 octets. Une correction lente de gain récupère la salve intermédiaire. La recherche de salves et le suivi de phase BPSK sont automatiques. La source est de l’audio mono de récepteur ; les fréquences restent audio et aucun IQ RF original n’est revendiqué.

Le corpus PSK inclut aussi **PicSat** : une reprise automatique du contexte de début récupère une trame AX.25 UI à CRC valide, avec 114 octets de charge utile. Le rapport AX.25 distingue les segments trop courts, les erreurs de débourrage/alignement, de CRC et de structure. Les diagnostics restent téléchargeables sans exporter de faux contenu.

**AO-73 / AO-40 FEC** : récupération automatique de 256 octets après synchronisation, Viterbi et deux vérifications Reed-Solomon. L’interface distingue cette validation du CRC. Voir [formats, budgets et limites](docs/AO40_FEC.md).

Une [interprétation partielle FUNcube-1 FM](docs/FUNCUBE_TELEMETRY.md) affiche maintenant les premières mesures du paquet AO-73 : batterie **8140 mV**, courant système **206 mA**, séquence **2543**. Le profil reste candidat, les indicateurs de validité sont conservés et la télémétrie peut être exportée en JSON.

La chaîne **16-QAM automatique** fournit une constellation et des symboles/bits candidats exportables, directement ou sur des canaux spectraux détectés. L’entrée directe accepte quatre échantillons par symbole et les fréquences source jusqu’à 250 Méch/s, avec budgets bornés et conservation des unités physiques. Une référence matérielle conduite à 28 GHz donne cinq constellations acceptées sur six à 50 Mbaud, et aucun candidat QAM sur les 26 autres captures du corpus. La comparaison au PRBS15 annoncé retrouve zéro erreur sur 17 904 bits de vérification par capture, après acquisition sur un préfixe séparé. La sixième capture reste refusée avec une EVM d’environ 22 % et 3,41 % d’erreurs sur la suite PRBS du premier filtre ; les motifs de refus sont enregistrés. Cette mesure de laboratoire reste distincte des exports génériques et de la validation d’un protocole ou CRC : [méthode, résultats et limites](docs/QAM16.md).

Un banc comparatif teste trois corrections apprises sur un préfixe, sans utiliser le PRBS pour traiter le signal. Sur la capture faible, elles donnent 694, 645 et 640 erreurs, contre 610 pour la référence : le traitement générique est conservé. Le rapport distingue l’évolution de l’EVM de celle des erreurs binaires.

Une étude supplémentaire compare trois fenêtres de suivi de phase aveugle et un bruit I/Q corrélé sur une calibration PRBS figée. Elles donnent 621 à 750 et 611 erreurs, contre les 602 de la décision probabiliste actuelle ; les cinq captures fortes restent sans erreur. Les diagnostics des résidus et la prédiction sous un modèle de bruit blanc sont documentés dans [l’étude QAM](docs/QAM16.md#recherche-de-phase-variable-et-de-bruit-iq-corrélé). Ces essais restent hors du chemin d’acceptation automatique.

Le banc teste aussi un détecteur de séquences BCJR à seize états et un mélange de deux bruits gaussiens. Sur la capture faible, le BCJR donne 634–637 erreurs avec apprentissage sur préfixe et 615 sur toute la fenêtre non étiquetée ; le modèle de bruit impulsionnel en donne 607. Aucun ne bat les 602 erreurs actuelles. Les six méthodes gardent zéro erreur sur les cinq captures fortes ; [méthodes, résultats et limites](docs/QAM16.md#détection-de-séquences-et-bruit-impulsionnel).

Une [revue bibliographique et du code disponible](docs/QAM_LITERATURE_REVIEW.md) identifie les prochaines expériences : filtrage appris sur les IQ, égalisation fractionnaire à deux points par symbole et synchronisation polyphasée. Le premier [témoin fractionnaire sur préfixe](docs/QAM16.md#filtres-fractionnaires-appris-sur-préfixe) est mesuré avec deux contrôles et vingt-huit voies : les choix sur préfixe donnent 638, 636 et 635 erreurs, contre 602 actuellement. Les cinq captures fortes restent sans erreur. Ces essais ne constituent ni une limite démontrée du fichier brut ni l’implémentation d’une acquisition CMA/MCMA–RDE.

La [calibration sur des captures fortes séparées](docs/QAM16.md#calibration-à-partir-des-captures-fortes) donne 617 et 620 erreurs ; son adaptation de Wiener au bruit moyen mesuré en donne 612 et 610. Les paramètres sont choisis sans les bits attendus de la capture faible. Le meilleur résultat exploratoire à 599 erreurs n’étant pas retenu par cette règle, la référence à 602 reste conservée. Les contrôles forts avec enregistrement exclu restent sans erreur.

Les candidats 16-QAM acceptés proposent aussi un export de **fiabilité par bit (LLR)**, avec estimation aveugle du gain et du bruit. La décision bit par bit, avec la table de laboratoire acquise sur le préfixe, réduit les erreurs de la capture faible de 610 à 602 sur 17 904 bits ; les cinq captures plus fortes restent à zéro. Ce gain modeste conserve les seuils et le refus générique de la capture faible. Les LLR génériques gardent la convention binaire naturelle et préparent l’entrée de futurs décodeurs avec correction d’erreurs.

La recherche d’horloge 16-QAM tolère désormais les écarts positifs autour de quatre échantillons nominaux par symbole. Une référence synthétique à +500 ppm, auparavant refusée, est récupérée ; à +175 ppm, l’EVM passe d’environ 9,65 % à 3,68 % et le débit n’est plus plafonné artificiellement. Les seuils de validation restent identiques et les résultats matériels précédents sont conservés.

## ADS-B flight identification and airborne position

Le récepteur extrait maintenant les indicatifs TC1–4 et les positions aériennes CPR TC9–18 à partir des trames CRC valides DF17 et DF18 CF0/1. Une paire pair/impair de même adresse et même domaine DF/control, reçue à dix secondes d’intervalle au plus dans une même analyse, fournit latitude et longitude sans position préalable du récepteur. Les coordonnées, l’indicatif, les codes CPR et la provenance de la paire sont conservés dans le rapport JSON ; l’interface affiche ces nouveaux champs. Les trames isolées restent visibles sans position inventée. Les positions de surface, le CPR local, les trames GNSS TC20–22 et le suivi entre instantanés restent hors périmètre. [Méthode, références et limites](docs/ADS_B.md).

Les messages ADS-B TC19 apportent aussi vitesse au sol et route, vitesse air IAS/TAS, cap diffusé avec référence résolue à partir d’un statut aérien récent lorsqu’il est disponible, et vitesse verticale avec source GNSS/barométrique. Les valeurs absentes restent distinctes des zéros. L’interface, le rapport JSON et le test navigateur couvrent ces champs ; [détails et limites](docs/ADS_B.md#vitesses-et-direction-du-mouvement).

Les statuts ADS-B TC31 v1/v2 ajoutent les catégories de précision déclarées NACp/SIL et, avec un contexte aérien récent du même émetteur, la référence du cap et NACv. Le rapport conserve le statut source et son âge ; la causalité, l’expiration et les versions inconnues sont contrôlées. Ces catégories ne constituent pas une mesure indépendante de la précision. [Périmètre et règles d’association](docs/ADS_B.md#statut-opérationnel-et-qualité-déclarée).

L’intégrité NIC des positions aériennes et son rayon de confinement sont aussi décodés sous contexte v1/v2. Pour une position CPR globale, le rapport conserve les deux membres puis retient le NIC le plus faible et le rayon le plus grand. Un contexte absent ou une combinaison réservée ne devient pas une borne supposée. [Méthode et limites](docs/ADS_B.md#intégrité-nic-des-positions-aériennes).
