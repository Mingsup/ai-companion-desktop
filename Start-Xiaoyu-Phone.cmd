@echo off
setlocal
set "ANDROID_SDK_ROOT=D:\AI-Habitat\android-sdk"
set "ANDROID_AVD_HOME=D:\AI-Habitat\android-avd"
start "Xiaoyu Phone" "%ANDROID_SDK_ROOT%\emulator\emulator.exe" -avd XiaoyuPhone_API35 -gpu auto -no-boot-anim
endlocal
