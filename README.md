# LPC1768 Flash Audio Player

A standalone WAV/audio player built on the **Open1768 (LPC1768)** development board. Tracks are pre-loaded from a PC over UART, stored in external **AT45DB041D SPI Flash**, and played back through a **DAC + speaker module**, controlled entirely through a touchscreen UI — no OS, no SD card, no MP3 decoder on the device.

![platform](https://img.shields.io/badge/platform-LPC1768%20%2F%20Open1768-blue)
![language](https://img.shields.io/badge/firmware-C-informational)
![tooling](https://img.shields.io/badge/upload%20tool-Python-yellow)

## Overview

The device stores up to **4 tracks** in fixed-size Flash slots and lets the user browse and play them from a simple touchscreen interface: `«` (previous), `PLAY/STOP`, `»` (next), plus a live status line and progress bar. Loading new music only requires a PC; once tracks are flashed, the player runs completely standalone.

A companion Python script (`skrypt.py`) handles the PC side: it converts any audio file supported by `ffmpeg` (mp3, wav, ogg, flac, aac, …) into raw 8-bit unsigned PCM at 8 kHz mono, pads or trims it to fit a Flash slot exactly, and streams it to the microcontroller over UART.

## Features

- Playback of up to 4 tracks stored in external Flash, selectable via touchscreen
- Play/stop control with real-time progress bar and status display
- Timer-interrupt-driven DAC output, decoupled from the UI loop for glitch-free audio
- UART-based upload mode: drop in new tracks from a PC with a single Python command
- UART diagnostics: startup info, Flash ID, touch events, upload progress
- Automatic Flash page-size configuration on first boot (256 B binary mode)

## Hardware

| Component | Role |
|---|---|
| Open1768 board (LPC1768) | Main controller — Flash comms, LCD, touch, UART, timer, DAC |
| AT45DB041D SPI Flash | Stores 4 tracks as fixed 512-page slots |
| 3.2" TFT LCD (HY32D) + touch panel | User interface |
| Waveshare 3972 speaker module | Analog audio output from DAC (needs separate 5V + GND from the board, in addition to the AOUT signal) |
| PC with Python + ffmpeg | Prepares and uploads tracks |

### Key connections

| Signal | LPC1768 pin | Notes |
|---|---|---|
| Flash SCK / MISO / MOSI / CS | P0.15 / P0.17 / P0.18 / P0.16 | SPI0 (SSP0) |
| Flash RESET / WP | P0.21 / P4.29 | Set during init |
| DAC → speaker module (AOUT) | P0.26 | Also needs 5V + GND wired to the speaker module |
| UART to PC | UART0 (P0.2 / P0.3) | 115200 baud, 8N1 |
| Touch panel | SSP1 + CS/INT | ~500 kHz |

All modules share a common ground with the Open1768 board.

## Software

| File | Purpose |
|---|---|
| `main.c` | Player logic: initialization, touch handling, playback/upload state machines, UI rendering |
| `skrypt.py` | PC-side tool — converts and uploads tracks over UART |

The SPI driver for the AT45DB041D Flash chip is maintained as its own repository:
👉 **[AT45DB041D-SPI-Driver](https://github.com/tsuruguu/AT45DB041D-SPI-Driver)**

LCD, touch-panel, and character-drawing support (`Open1768_LCD`, `LCD_ILI9325`, `TP_Open1768`, `asciiLib`) come from the board vendor's libraries and are required to build the project in Keil µVision, but aren't part of this repo's own code.

### Audio format

| Parameter | Value |
|---|---|
| Sample rate | 8000 Hz |
| Channels | 1 (mono) |
| Sample format | 8-bit unsigned PCM (silence = `0x80`) |
| Max tracks | 4 |
| Slot size | 512 pages × 256 B = 131072 B (~16.4 s) |

Tracks longer than a slot are trimmed; shorter tracks are padded with silence, so every slot is exactly the same size and the firmware never needs to store per-track lengths.

## Building & flashing the firmware

1. Open the project in **Keil µVision** and build it.
2. Flash it to the Open1768 board.
3. On first boot, if the Flash isn't yet in 256 B binary-page mode, the firmware configures it and prints:
   ```
   UWAGA: Flash skonfigurowany na 256B, wymagany power cycle!
   ```
   Power-cycle the board once after seeing this message.

## Uploading tracks

```bash
pip install pyserial
python skrypt.py --port COM3 --tracks track1.mp3 track2.wav track3.flac track4.mp3
```

- Converts each file with `ffmpeg`, trims/pads it to the slot size, then opens the UART port.
- Sends `U` to put the board into upload mode; waits for `TRYB WGRYWANIA!` from the MCU.
- Streams each track page-by-page (256 B), waiting for an `OK` acknowledgment after every page before sending the next — Flash writes aren't instantaneous, so this keeps the transfer reliable.
- Prints a live progress bar per track and confirms on `ZAKONCZONE WGRYWANIE!`.

Once uploading finishes, the player is ready to use immediately.

## Limitations

- 4 tracks max, ~16.4 s each, mono, 8-bit/8 kHz quality
- No real-time WAV/MP3 decoding on-device — all conversion happens on the PC beforehand
- Track list is fixed by slot number (no on-screen track names)

## Possible extensions

- Track names on screen instead of slot numbers
- Volume control via sample scaling before DAC output
- A dedicated pause mode independent of stop
- Larger Flash or SD card support for more/longer tracks
- Higher sample rate for better audio quality
