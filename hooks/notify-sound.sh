#!/usr/bin/env bash
# Notification hook: play an alarming sound when Claude Code needs the user's
# answer or permission (the Notification event covers permission prompts and
# idle "waiting for input" notices). Best-effort + cross-platform; never fails.

# Windows sound to play under WSL (any file in C:\Windows\Media).
WSL_SOUND='C:\Windows\Media\Windows Notify System Generic.wav'

play_wsl() {
  command -v powershell.exe >/dev/null 2>&1 || return 1
  # PlaySync blocks until the clip ends, so the process won't exit early.
  # ([console]::beep was dropped: its square-wave tones sounded harsh.)
  powershell.exe -NoProfile -Command \
    "(New-Object Media.SoundPlayer '$WSL_SOUND').PlaySync()" \
    >/dev/null 2>&1
}

play_mac() {
  command -v afplay >/dev/null 2>&1 || return 1
  for f in /System/Library/Sounds/Sosumi.aiff /System/Library/Sounds/Glass.aiff; do
    [ -f "$f" ] && { afplay "$f" >/dev/null 2>&1 && return 0; }
  done
  return 1
}

play_linux() {
  for p in paplay aplay; do
    command -v "$p" >/dev/null 2>&1 || continue
    for f in /usr/share/sounds/freedesktop/stereo/dialog-warning.oga \
             /usr/share/sounds/freedesktop/stereo/bell.oga \
             /usr/share/sounds/alsa/Front_Center.wav; do
      [ -f "$f" ] && { "$p" "$f" >/dev/null 2>&1 && return 0; }
    done
  done
  command -v canberra-gtk-play >/dev/null 2>&1 && canberra-gtk-play -i bell >/dev/null 2>&1 && return 0
  return 1
}

play_wsl || play_mac || play_linux || printf '\a\a\a' > /dev/tty 2>/dev/null || printf '\a\a\a'

exit 0
