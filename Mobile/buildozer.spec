[app]
title = Malarz 3D
package.name = malarz3d
package.domain = org.projekt.malarz3d
source.dir = .
source.include_exts = py,kv,png,jpg,atlas,txt
version = 0.1.0
requirements = python3,kivy,websocket-client
orientation = portrait
fullscreen = 0

android.permissions = INTERNET,ACCESS_NETWORK_STATE,ACCESS_WIFI_STATE,WAKE_LOCK
android.api = 33
android.minapi = 23
android.archs = arm64-v8a
android.allow_backup = True

[buildozer]
log_level = 2
warn_on_root = 1