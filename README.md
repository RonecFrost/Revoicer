# Revoicer — Windows 0.2 / Android 0.1

Local CPU-only Windows NPC voice workshop. Early test build; no AI or online accounts. Optional Android controller. Pitch is granular and resonance is tone shaping, not true formant conversion.

## Quick start
1. Download Revoicer.exe from Releases. Install [VB-CABLE](https://vb-audio.com/Cable/) separately if you do not already have it.
2. In Windows sound settings, set the cable playback and recording devices to 48 kHz if necessary.
3. Open Revoicer, select your actual microphone and **CABLE Input** as Discord output. Choose headphones for optional monitoring (never speakers near your mic). Start audio.
4. In Discord Voice & Video, set input to **CABLE Output** and output to your headphones. Disable Krisp/noise suppression, echo cancellation and automatic gain if they interfere with creature effects. Keep Discord's input sensitivity appropriate.
5. Click a preset or adjust the fifteen controls live. Save custom presets by name. Natural voice bypass leaves the raw microphone signal intact.

Select WASAPI devices if available. If a device refuses 48 kHz or audio breaks up, try another Windows host API listing. Revoicer uses independent input and output streams with bounded queues; clock drift may cause occasional interruptions. Hardware latency and sound quality need testing. Device changes require stopping and restarting audio. Presets are stored in ~/Revoicer/presets.json. No voice audio is saved or sent to any server by Revoicer.

## Source
Python 3.12 recommended. Run `python -m pip install -r requirements.txt`, `python -m unittest test_voice`, then `python revoicer.py`.
Windows build: `python -m PyInstaller --noconfirm --clean --onefile --windowed --name Revoicer --collect-all sounddevice --collect-all _sounddevice_data revoicer.py`.

The release workflow tests DSP and packages a Windows x64 executable. It does not test physical microphone or Discord hardware.

## Later
Reference-based non-AI matching, more sophisticated formants, modular effects, hotkeys, and optional local AI.

## Android voice workshop
Download Revoicer-Android-v0.1.apk from the android-v0.1 release. This is a debug-signed test build (Android 8+). Grant microphone access, record up to 30 seconds, set effects and press Play processed. The same recording can be auditioned repeatedly; only presets persist after closing the app. Future debug-signed builds may require uninstalling first, which erases local presets.

## Pairing
Use the Windows v0.2 or newer executable, click Phone remote, enter the PC's private IPv4 address (shown by ipconfig), and copy its session token to the Android app. Dismiss the dialog. Both devices must be on the same trusted private network; allow Windows firewall access for private networks only if needed. Click Connect / refresh PC presets. You can activate PC presets, apply your current sliders, upload a named preset (duplicate names are rejected), or copy PC presets into your phone editor. The server is off by default and stops when the desktop app closes. Click Phone remote again to stop it.

This prototype uses authenticated but unencrypted HTTP on a private LAN. Do not port-forward it or use it on untrusted networks. The session token changes each time you start the server. Only preset parameters and control commands travel over the network, not audio. Android DSP is a close approximation of the Windows processor, not bit-identical. Neither physical phone audio nor LAN connectivity has been device-tested.
