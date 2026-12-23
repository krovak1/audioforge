; Soubor musí zůstat v UTF-8 s BOM, jinak NSIS na Windows rozbije háčky a čárky.
; makensis -DVER=0.1.0 -DSRC=<složka s AudioForge.exe> -DOUT=<soubor.exe> audioforge.nsi
Unicode true
SetCompressor /SOLID lzma
!include "MUI2.nsh"
!include "x64.nsh"
!define REG "Software\Microsoft\Windows\CurrentVersion\Uninstall\AudioForge"
!define EXE "$INSTDIR\AudioForge.exe"

Name "AudioForge ${VER}"
OutFile "${OUT}"
InstallDir "$PROGRAMFILES64\AudioForge"
InstallDirRegKey HKLM "${REG}" "InstallLocation"
RequestExecutionLevel admin
ManifestDPIAware true
VIProductVersion "${VER}.0"
VIAddVersionKey /LANG=0 "ProductName" "AudioForge"
VIAddVersionKey /LANG=0 "FileDescription" "Instalátor aplikace AudioForge"
VIAddVersionKey /LANG=0 "FileVersion" "${VER}"
VIAddVersionKey /LANG=0 "LegalCopyright" "GPL-3.0-or-later"

!define MUI_ICON "audioforge.ico"
!define MUI_UNICON "audioforge.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION RunApp
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Czech"
!insertmacro MUI_LANGUAGE "English"

LangString S_DESK ${LANG_CZECH} "Ikona na ploše"
LangString S_DESK ${LANG_ENGLISH} "Desktop icon"
LangString S_MENU ${LANG_CZECH} "Nabídka AudioForge v Průzkumníku"
LangString S_MENU ${LANG_ENGLISH} "AudioForge menu in Explorer"
LangString S_64 ${LANG_CZECH} "AudioForge vyžaduje 64bitové Windows 10 nebo 11."
LangString S_64 ${LANG_ENGLISH} "AudioForge requires 64-bit Windows 10 or 11."
LangString M_PLAY ${LANG_CZECH} "Přehrát"
LangString M_PLAY ${LANG_ENGLISH} "Play"
LangString M_ADD ${LANG_CZECH} "Přidat do playlistu"
LangString M_ADD ${LANG_ENGLISH} "Add to playlist"
LangString M_TAGS ${LANG_CZECH} "Upravit značky (ID3)"
LangString M_TAGS ${LANG_ENGLISH} "Edit tags (ID3)"
LangString M_ID ${LANG_CZECH} "Rozpoznat hudbu"
LangString M_ID ${LANG_ENGLISH} "Identify music"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "$(S_64)" /SD IDOK
    Abort
  ${EndIf}
  SetRegView 64
FunctionEnd
Function un.onInit
  SetRegView 64
FunctionEnd

; Aplikaci spustí Průzkumník, aby neběžela s právy správce po instalátoru.
Function RunApp
  Exec '"$WINDIR\explorer.exe" "${EXE}"'
FunctionEnd

!macro CLOSEAPP
  nsExec::Exec '"$SYSDIR\taskkill.exe" /F /IM AudioForge.exe'
  Pop $0
  Sleep 400
!macroend

; Podmenu AudioForge > Přehrát / Přidat do playlistu / Upravit značky
!macro VERB KEY N TEXT ARG
  WriteRegStr HKLM "${KEY}\shell\${N}" "MUIVerb" "${TEXT}"
  WriteRegStr HKLM "${KEY}\shell\${N}" "MultiSelectModel" "Player"
  WriteRegStr HKLM "${KEY}\shell\${N}\command" "" '"${EXE}" ${ARG} "%1"'
!macroend
!macro MENU CLS
  WriteRegStr HKLM "Software\Classes\${CLS}\shell\AudioForge" "MUIVerb" "AudioForge"
  WriteRegStr HKLM "Software\Classes\${CLS}\shell\AudioForge" "Icon" "${EXE}"
  WriteRegStr HKLM "Software\Classes\${CLS}\shell\AudioForge" "SubCommands" ""
  WriteRegStr HKLM "Software\Classes\${CLS}\shell\AudioForge" "MultiSelectModel" "Player"
  !insertmacro VERB "Software\Classes\${CLS}\shell\AudioForge" "1play" "$(M_PLAY)" "--play"
  !insertmacro VERB "Software\Classes\${CLS}\shell\AudioForge" "2add" "$(M_ADD)" "--enqueue"
  !insertmacro VERB "Software\Classes\${CLS}\shell\AudioForge" "3tags" "$(M_TAGS)" "--tags"
  !insertmacro VERB "Software\Classes\${CLS}\shell\AudioForge" "4ident" "$(M_ID)" "--identify"
!macroend
!macro UNMENU CLS
  DeleteRegKey HKLM "Software\Classes\${CLS}\shell\AudioForge"
!macroend

Section "AudioForge" SEC_APP
  SectionIn RO
  SetShellVarContext all
  !insertmacro CLOSEAPP
  RMDir /r "$INSTDIR\_internal"
  SetOutPath "$INSTDIR"
  File /r "${SRC}\*.*"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  CreateShortcut "$SMPROGRAMS\AudioForge.lnk" "${EXE}"
  WriteRegStr HKLM "${REG}" "DisplayName" "AudioForge"
  WriteRegStr HKLM "${REG}" "DisplayVersion" "${VER}"
  WriteRegStr HKLM "${REG}" "Publisher" "Marek Chromý"
  WriteRegStr HKLM "${REG}" "DisplayIcon" "${EXE}"
  WriteRegStr HKLM "${REG}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${REG}" "URLInfoAbout" "https://github.com/krovak1/audioforge"
  WriteRegStr HKLM "${REG}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKLM "${REG}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKLM "${REG}" "NoModify" 1
  WriteRegDWORD HKLM "${REG}" "NoRepair" 1
  SectionGetSize ${SEC_APP} $0
  WriteRegDWORD HKLM "${REG}" "EstimatedSize" $0
  ; „Otevřít v programu“ a výchozí aplikace ve Windows
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe" "FriendlyAppName" "AudioForge"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\shell\open\command" "" '"${EXE}" "%1"'
  WriteRegStr HKLM "Software\Classes\AudioForge.File" "" "AudioForge"
  WriteRegStr HKLM "Software\Classes\AudioForge.File\DefaultIcon" "" "${EXE},0"
  WriteRegStr HKLM "Software\Classes\AudioForge.File\shell\open\command" "" '"${EXE}" "%1"'
  WriteRegStr HKLM "Software\AudioForge\Capabilities" "ApplicationName" "AudioForge"
  WriteRegStr HKLM "Software\AudioForge\Capabilities" "ApplicationDescription" "Přehrávač hudby a rádií"
  WriteRegStr HKLM "Software\RegisteredApplications" "AudioForge" "Software\AudioForge\Capabilities"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".mp3" ""
  WriteRegStr HKLM "Software\Classes\.mp3\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".mp3" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".flac" ""
  WriteRegStr HKLM "Software\Classes\.flac\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".flac" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".ogg" ""
  WriteRegStr HKLM "Software\Classes\.ogg\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".ogg" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".oga" ""
  WriteRegStr HKLM "Software\Classes\.oga\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".oga" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".opus" ""
  WriteRegStr HKLM "Software\Classes\.opus\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".opus" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".m4a" ""
  WriteRegStr HKLM "Software\Classes\.m4a\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".m4a" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".m4b" ""
  WriteRegStr HKLM "Software\Classes\.m4b\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".m4b" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".aac" ""
  WriteRegStr HKLM "Software\Classes\.aac\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".aac" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".wav" ""
  WriteRegStr HKLM "Software\Classes\.wav\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".wav" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".wma" ""
  WriteRegStr HKLM "Software\Classes\.wma\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".wma" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".ape" ""
  WriteRegStr HKLM "Software\Classes\.ape\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".ape" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".wv" ""
  WriteRegStr HKLM "Software\Classes\.wv\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".wv" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".aif" ""
  WriteRegStr HKLM "Software\Classes\.aif\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".aif" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".aiff" ""
  WriteRegStr HKLM "Software\Classes\.aiff\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".aiff" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".mka" ""
  WriteRegStr HKLM "Software\Classes\.mka\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".mka" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".mpc" ""
  WriteRegStr HKLM "Software\Classes\.mpc\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".mpc" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".mp2" ""
  WriteRegStr HKLM "Software\Classes\.mp2\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".mp2" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".m3u" ""
  WriteRegStr HKLM "Software\Classes\.m3u\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".m3u" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".m3u8" ""
  WriteRegStr HKLM "Software\Classes\.m3u8\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".m3u8" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".pls" ""
  WriteRegStr HKLM "Software\Classes\.pls\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".pls" "AudioForge.File"
  WriteRegStr HKLM "Software\Classes\Applications\AudioForge.exe\SupportedTypes" ".wsz" ""
  WriteRegStr HKLM "Software\Classes\.wsz\OpenWithProgids" "AudioForge.File" ""
  WriteRegStr HKLM "Software\AudioForge\Capabilities\FileAssociations" ".wsz" "AudioForge.File"
SectionEnd

Section "$(S_MENU)" SEC_MENU
  !insertmacro MENU "SystemFileAssociations\.mp3"
  !insertmacro MENU "SystemFileAssociations\.flac"
  !insertmacro MENU "SystemFileAssociations\.ogg"
  !insertmacro MENU "SystemFileAssociations\.oga"
  !insertmacro MENU "SystemFileAssociations\.opus"
  !insertmacro MENU "SystemFileAssociations\.m4a"
  !insertmacro MENU "SystemFileAssociations\.m4b"
  !insertmacro MENU "SystemFileAssociations\.aac"
  !insertmacro MENU "SystemFileAssociations\.wav"
  !insertmacro MENU "SystemFileAssociations\.wma"
  !insertmacro MENU "SystemFileAssociations\.ape"
  !insertmacro MENU "SystemFileAssociations\.wv"
  !insertmacro MENU "SystemFileAssociations\.aif"
  !insertmacro MENU "SystemFileAssociations\.aiff"
  !insertmacro MENU "SystemFileAssociations\.mka"
  !insertmacro MENU "SystemFileAssociations\.mpc"
  !insertmacro MENU "SystemFileAssociations\.mp2"
  !insertmacro MENU "SystemFileAssociations\.m3u"
  !insertmacro MENU "SystemFileAssociations\.m3u8"
  !insertmacro MENU "SystemFileAssociations\.pls"
  !insertmacro MENU "Directory"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd

Section "$(S_DESK)" SEC_DESK
  SetShellVarContext all
  CreateShortcut "$DESKTOP\AudioForge.lnk" "${EXE}"
SectionEnd

Section "Uninstall"
  SetShellVarContext all
  !insertmacro CLOSEAPP
  !insertmacro UNMENU "SystemFileAssociations\.mp3"
  DeleteRegValue HKLM "Software\Classes\.mp3\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.flac"
  DeleteRegValue HKLM "Software\Classes\.flac\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.ogg"
  DeleteRegValue HKLM "Software\Classes\.ogg\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.oga"
  DeleteRegValue HKLM "Software\Classes\.oga\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.opus"
  DeleteRegValue HKLM "Software\Classes\.opus\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.m4a"
  DeleteRegValue HKLM "Software\Classes\.m4a\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.m4b"
  DeleteRegValue HKLM "Software\Classes\.m4b\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.aac"
  DeleteRegValue HKLM "Software\Classes\.aac\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.wav"
  DeleteRegValue HKLM "Software\Classes\.wav\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.wma"
  DeleteRegValue HKLM "Software\Classes\.wma\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.ape"
  DeleteRegValue HKLM "Software\Classes\.ape\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.wv"
  DeleteRegValue HKLM "Software\Classes\.wv\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.aif"
  DeleteRegValue HKLM "Software\Classes\.aif\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.aiff"
  DeleteRegValue HKLM "Software\Classes\.aiff\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.mka"
  DeleteRegValue HKLM "Software\Classes\.mka\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.mpc"
  DeleteRegValue HKLM "Software\Classes\.mpc\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.mp2"
  DeleteRegValue HKLM "Software\Classes\.mp2\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.m3u"
  DeleteRegValue HKLM "Software\Classes\.m3u\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.m3u8"
  DeleteRegValue HKLM "Software\Classes\.m3u8\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.pls"
  DeleteRegValue HKLM "Software\Classes\.pls\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "SystemFileAssociations\.wsz"
  DeleteRegValue HKLM "Software\Classes\.wsz\OpenWithProgids" "AudioForge.File"
  !insertmacro UNMENU "Directory"
  DeleteRegKey HKLM "Software\Classes\Applications\AudioForge.exe"
  DeleteRegKey HKLM "Software\Classes\AudioForge.File"
  DeleteRegKey HKLM "Software\AudioForge"
  DeleteRegValue HKLM "Software\RegisteredApplications" "AudioForge"
  ; maže se jen to, co nainstaloval instalátor – ne celá zvolená složka
  RMDir /r "$INSTDIR\_internal"
  Delete "${EXE}"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\AudioForge.lnk"
  Delete "$DESKTOP\AudioForge.lnk"
  DeleteRegKey HKLM "${REG}"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd
