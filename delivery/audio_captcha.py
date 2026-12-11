import os
import subprocess
import tempfile

import requests
import speech_recognition as sr

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
BFRAME = 'iframe[src*="recaptcha/api2/bframe"]'


def solve_audio(page, attempts=3):
    """reCAPTCHA audio challenge — free, Google STT se."""
    for _ in range(attempts):
        try:
            frame = page.frame_locator(BFRAME).first
            frame.locator("#recaptcha-audio-button").click(timeout=8_000)
            page.wait_for_timeout(2_500)

            link = frame.locator(".rc-audiochallenge-tdownload-link").first
            link.wait_for(state="visible", timeout=15_000)
            url = link.get_attribute("href")
            if not url:
                continue

            audio = requests.get(url, headers={"User-Agent": UA}, timeout=30).content
            folder = tempfile.mkdtemp()
            mp3 = os.path.join(folder, "a.mp3")
            wav = os.path.join(folder, "a.wav")
            with open(mp3, "wb") as handle:
                handle.write(audio)

            subprocess.run(
                ["ffmpeg", "-y", "-i", mp3, "-ar", "16000", "-ac", "1", wav],
                capture_output=True, timeout=60,
            )

            recognizer = sr.Recognizer()
            with sr.AudioFile(wav) as source:
                clip = recognizer.record(source)
            text = recognizer.recognize_google(clip)

            frame.locator("#audio-response").fill(text)
            frame.locator("#recaptcha-verify-button").click(timeout=8_000)
            page.wait_for_timeout(3_000)

            if "challenge/recaptcha" not in page.url:
                return True
        except Exception:
            continue
    return False
