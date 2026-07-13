#!/usr/bin/env python3
"""
Flash uploader dla AT45DB041D / LPC1768 odtwarzacza WAV
Konwertuje do raw 8-bit PCM 8kHz mono i wysyła przez UART.

Użycie:
    python3 flash_upload.py --port COM3 --tracks piosenka1.mp3 piosenka2.wav ...

Obsługiwane formaty wejściowe (przez ffmpeg):
    .mp3, .wav, .ogg, .flac, .aac, .m4a, .wma, .opus — cokolwiek ffmpeg rozumie
"""

import argparse
import subprocess
import tempfile
import time
import os
import sys

import serial  # pip install pyserial

# ── Stałe zgodne z main.c ──────────────────────────────────────────────────
PAGES_PER_TRACK  = 512       # Zmienione z 390 na 512 (cała pamięć podzielona na 4)
PAGE_SIZE        = 256       # tryb binarny 256B
BYTES_PER_TRACK  = PAGES_PER_TRACK * PAGE_SIZE   # 131 072 bajtów = ~16.4s
SAMPLE_RATE      = 8000      # Hz — musi zgadzać się z Timer0 MR0=3124
MAX_TRACKS       = 4     

UART_BAUD        = 115200
UART_TIMEOUT     = 10        # sekund na odbiór "OK" po każdej stronie


def convert_to_raw(input_path: str, output_path: str) -> None:
    """Konwertuje dowolny plik audio → raw 8-bit unsigned PCM 8kHz mono."""
    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-ar", str(SAMPLE_RATE),   # częstotliwość próbkowania
        "-ac", "1",                 # mono
        "-f", "u8",                 # 8-bit unsigned
        output_path
    ]
    print(f"  [ffmpeg] {os.path.basename(input_path)} → raw PCM...")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  BŁĄD ffmpeg:\n{result.stderr}")
        sys.exit(1)


def pad_or_trim(data: bytes, target_len: int) -> bytes:
    """Przytnij lub uzupełnij zerami (cisza = 0x80 dla unsigned PCM) do target_len."""
    if len(data) >= target_len:
        return data[:target_len]
    # cisza w 8-bit unsigned = 128 (0x80)
    return data + bytes([0x80] * (target_len - len(data)))


def wait_for_ok(ser: serial.Serial, timeout: float = UART_TIMEOUT) -> bool:
    """Czeka na 'OK' od mikrokontrolera po każdej stronie."""
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if ser.in_waiting:
            buf += ser.read(ser.in_waiting)
            if b"OK" in buf:
                return True
        time.sleep(0.001)
    return False


def upload_track(ser: serial.Serial, raw_data: bytes, track_idx: int) -> None:
    """Wysyła jeden utwór (PAGES_PER_TRACK stron) przez UART."""
    total_pages = PAGES_PER_TRACK
    print(f"  Wysyłam {total_pages} stron ({len(raw_data)} bajtów)...")

    for page in range(total_pages):
        chunk = raw_data[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]

        ser.write(chunk)
        ser.flush()

        if not wait_for_ok(ser):
            print(f"  BŁĄD: timeout na stronie {page} utworu {track_idx + 1}")
            sys.exit(1)

        # Pasek postępu
        progress = (page + 1) / total_pages
        bar = int(progress * 40)
        print(f"\r  [{('#' * bar).ljust(40)}] {page+1}/{total_pages}", end="", flush=True)

    print()  # nowa linia po pasku


def main():
    parser = argparse.ArgumentParser(description="Flash uploader dla LPC1768 odtwarzacza")
    parser.add_argument("--port",   required=True, help="Port szeregowy, np. COM3 lub /dev/ttyUSB0")
    parser.add_argument("--baud",   type=int, default=UART_BAUD, help=f"Baud rate (domyślnie {UART_BAUD})")
    parser.add_argument("--tracks", nargs="+", required=True,
                        help="Pliki audio do wgrania (max 4), w kolejności slotów")
    args = parser.parse_args()

    if len(args.tracks) > MAX_TRACKS:
        print(f"BŁĄD: za dużo utworów ({len(args.tracks)}), maksimum to {MAX_TRACKS}.")
        sys.exit(1)

    # ── Krok 1: konwersja wszystkich plików przed otwarciem portu ──────────
    raw_tracks = []
    with tempfile.TemporaryDirectory() as tmpdir:
        for i, path in enumerate(args.tracks):
            if not os.path.exists(path):
                print(f"BŁĄD: plik nie istnieje: {path}")
                sys.exit(1)

            duration = BYTES_PER_TRACK / SAMPLE_RATE
            size_kb  = BYTES_PER_TRACK / 1024
            print(f"\nUtwór {i+1}/{len(args.tracks)}: {os.path.basename(path)}")
            print(f"  Slot flash: strony {i*PAGES_PER_TRACK}–{(i+1)*PAGES_PER_TRACK - 1}")
            print(f"  Docelowy rozmiar: {BYTES_PER_TRACK} B ({size_kb:.1f} KB) = {duration:.1f}s")

            raw_path = os.path.join(tmpdir, f"track_{i}.raw")
            convert_to_raw(path, raw_path)

            with open(raw_path, "rb") as f:
                raw = f.read()

            original_duration = len(raw) / SAMPLE_RATE
            print(f"  Długość po konwersji: {len(raw)} B = {original_duration:.1f}s")

            if len(raw) > BYTES_PER_TRACK:
                print(f"  ⚠ Utwór za długi — zostanie przycięty do {duration:.1f}s")
            elif len(raw) < BYTES_PER_TRACK:
                print(f"  ℹ Utwór krótszy niż slot — reszta wypełniona ciszą")

            raw_tracks.append(pad_or_trim(raw, BYTES_PER_TRACK))

        # ── Krok 2: otwórz port i wyślij żądanie ──────────────────────────
        print(f"\nOtwieranie portu {args.port} @ {args.baud} baud...")
        with serial.Serial(args.port, args.baud, timeout=1) as ser:
            time.sleep(1)  # Odczekaj chwilę na ustabilizowanie linii portu
            ser.reset_input_buffer()

            print("Wysyłam komendę przejścia w tryb wgrywania ('U')...")
            ser.write(b'U')
            ser.flush()

            print("Czekam na komunikat startowy MCU ('TRYB WGRYWANIA')...")
            deadline = time.time() + 10
            buf = b""
            while time.time() < deadline:
                if ser.in_waiting:
                    buf += ser.read(ser.in_waiting)
                    # Pokazuj na bieżąco co przysyła mikrokontroler
                    print(f"  MCU: {buf.decode(errors='replace').strip()}", end="\r")
                    if b"TRYB WGRYWANIA" in buf:
                        print(f"\n  ✓ MCU gotowy do odbioru danych!")
                        break
                time.sleep(0.05)
            else:
                print("\nBŁĄD: MCU nie odpowiedział na żądanie. Sprawdź połączenie.")
                sys.exit(1)

            # ── Krok 3: wyślij każdy utwór ────────────────────────────────
            for i, raw in enumerate(raw_tracks):
                print(f"\n── Utwór {i+1}/{len(raw_tracks)} ──")
                upload_track(ser, raw, i)
                print(f"  ✓ Utwór {i+1} wgrany.")

            # ── Krok 4: czekaj na potwierdzenie końca ─────────────────────
            print("\nCzekam na ZAKONCZONE WGRYWANIE...")
            deadline = time.time() + 120
            buf = b""
            printed_len = 0
            while time.time() < deadline:
                if ser.in_waiting:
                    buf += ser.read(ser.in_waiting)
                    # Pokazuj na bieżąco WSZYSTKO co przysyła MCU (np. linie diagnostyczne)
                    new_text = buf[printed_len:].decode(errors="replace")
                    if new_text:
                        print(f"  MCU: {new_text}", end="")
                        printed_len = len(buf)
                    if b"ZAKONCZONE" in buf or b"ZAKONCZO" in buf:
                        print("✓ Wgrywanie zakończone sukcesem!")
                        break
                time.sleep(0.05)

    print("\nGotowe! Możesz uruchomić odtwarzacz.")


if __name__ == "__main__":
    main()