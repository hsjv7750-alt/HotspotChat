[app]
title = HotspotChat
package.name = hotspotchat
package.domain = org.hotspot.chat

source.dir = .
source.include_exts = py,png,jpg,jpeg,kv,atlas,ttf,wav

version = 2.0

# IMPORTANT: python-bidi is pinned to 0.4.2 because newer versions (0.5+)
# changed their import path and break "from bidi.algorithm import get_display".
requirements = python3,kivy==2.3.0,pyjnius,plyer,arabic_reshaper==3.0.0,python-bidi==0.4.2

orientation = portrait
fullscreen = 0

android.permissions = INTERNET,ACCESS_NETWORK_STATE,ACCESS_WIFI_STATE,RECORD_AUDIO,WRITE_EXTERNAL_STORAGE,READ_EXTERNAL_STORAGE,READ_MEDIA_IMAGES,READ_MEDIA_AUDIO

android.api = 33
android.minapi = 21
android.ndk = 25b
android.archs = arm64-v8a
android.allow_backup = True
android.accept_sdk_license = True

p4a.bootstrap = sdl2

[buildozer]
log_level = 2
warn_on_root = 1
