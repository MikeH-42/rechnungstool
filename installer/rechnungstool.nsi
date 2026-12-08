; Installer für das Rechnungstool (NSIS 3, Unicode)
; Wird von bauen.sh aufgerufen: makensis -DVERSION=.. -DPAKET=.. -DQUELLE=.. -DAUSGABE=.. rechnungstool.nsi
;
; Installiert nur für den aktuellen Benutzer (keine Administratorrechte nötig) nach
; %LOCALAPPDATA%\Programs\Rechnungstool. Die Daten (Kunden, Rechnungen) liegen NICHT dort, sondern
; im Datenordner, der beim ersten Start gewählt wird. Deinstallation und Update lassen sie unberührt.

Unicode true
SetCompressor /SOLID lzma
RequestExecutionLevel user

!include "MUI2.nsh"
!include "LogicLib.nsh"

!define NAME "Rechnungstool"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Rechnungstool"

Name "${NAME} ${VERSION}"
OutFile "${AUSGABE}"
InstallDir "$LOCALAPPDATA\Programs\Rechnungstool"
InstallDirRegKey HKCU "Software\Rechnungstool" "Installationsordner"
BrandingText "${NAME} ${VERSION}"
ShowInstDetails nevershow
ShowUninstDetails nevershow

VIProductVersion "${VERSION}.0.0"
VIAddVersionKey /LANG=1031 "ProductName" "${NAME}"
VIAddVersionKey /LANG=1031 "FileDescription" "${NAME} – Installation"
VIAddVersionKey /LANG=1031 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1031 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1031 "LegalCopyright" ""

!define MUI_ICON "${QUELLE}/static/rechnungstool.ico"
!define MUI_UNICON "${QUELLE}/static/rechnungstool.ico"
!define MUI_ABORTWARNING

!define MUI_WELCOMEPAGE_TITLE "Willkommen beim Rechnungstool"
!define MUI_WELCOMEPAGE_TEXT "Dieses Programm installiert das Rechnungstool ${VERSION} auf diesem PC.$\r$\n$\r$\nEs wird nichts weiter benötigt – Python und alle Bestandteile werden mitinstalliert. Administratorrechte sind nicht nötig.$\r$\n$\r$\nBei einem Update bleiben Ihre Kunden, Rechnungen und Einstellungen erhalten.$\r$\n$\r$\nKlicken Sie auf „Weiter“, um fortzufahren."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "Installation abgeschlossen"
!define MUI_FINISHPAGE_TEXT "Das Rechnungstool ist installiert. Sie starten es über das Symbol „Rechnungstool“ auf dem Desktop oder im Startmenü.$\r$\n$\r$\nBeim ersten Start wählen Sie, wo Ihre Daten gespeichert werden, und tragen Ihre Firmendaten ein."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Rechnungstool jetzt starten"
!define MUI_FINISHPAGE_RUN_FUNCTION Starten
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "German"

; Laufendes Rechnungstool aus diesem Installationsordner beenden (Dateien wären sonst gesperrt)
!macro Beenden
  nsExec::Exec `powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Get-Process python,pythonw -ErrorAction SilentlyContinue | Where-Object { $$_.Path -like '$INSTDIR\*' } | Stop-Process -Force"`
  Pop $0
  Sleep 800
!macroend

Function Starten
  Exec '"$INSTDIR\python\pythonw.exe" "$INSTDIR\app\app.py"'
FunctionEnd

Section "Rechnungstool" SecMain
  SetShellVarContext current
  !insertmacro Beenden

  ; Alte Programmdateien entfernen (Daten liegen woanders und bleiben erhalten)
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"

  SetOutPath "$INSTDIR\python"
  File /r "${PAKET}/python/*.*"
  SetOutPath "$INSTDIR\app"
  File /r "${PAKET}/app/*.*"

  SetOutPath "$INSTDIR\app"
  CreateShortCut "$DESKTOP\Rechnungstool.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\app\app.py"' "$INSTDIR\app\static\rechnungstool.ico" 0 SW_SHOWNORMAL "" "Rechnungstool starten"
  CreateDirectory "$SMPROGRAMS\Rechnungstool"
  CreateShortCut "$SMPROGRAMS\Rechnungstool\Rechnungstool.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\app\app.py"' "$INSTDIR\app\static\rechnungstool.ico" 0 SW_SHOWNORMAL "" "Rechnungstool starten"
  CreateShortCut "$SMPROGRAMS\Rechnungstool\Rechnungstool (mit Meldungsfenster, zur Fehlersuche).lnk" "$INSTDIR\python\python.exe" '"$INSTDIR\app\app.py"' "$INSTDIR\app\static\rechnungstool.ico" 0 SW_SHOWNORMAL "" "Rechnungstool mit Konsolenfenster starten"
  CreateShortCut "$SMPROGRAMS\Rechnungstool\Weitere Firma anlegen.lnk" "$INSTDIR\python\pythonw.exe" '"$INSTDIR\app\app.py" --neue-firma' "$INSTDIR\app\static\rechnungstool.ico" 0 SW_SHOWNORMAL "" "Weitere Firma mit eigenen Daten auf diesem PC anlegen"
  CreateShortCut "$SMPROGRAMS\Rechnungstool\Anleitung.lnk" "$INSTDIR\app\static\anleitung.html" "" "" 0 SW_SHOWNORMAL "" "Anleitung"
  CreateShortCut "$SMPROGRAMS\Rechnungstool\Rechnungstool deinstallieren.lnk" "$INSTDIR\Deinstallieren.exe"

  WriteUninstaller "$INSTDIR\Deinstallieren.exe"
  WriteRegStr HKCU "Software\Rechnungstool" "Installationsordner" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\app\static\rechnungstool.ico"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "${NAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Deinstallieren.exe"'
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  !insertmacro Beenden
  Delete "$DESKTOP\Rechnungstool.lnk"
  Delete "$DESKTOP\Rechnungstool - *.lnk"
  RMDir /r "$SMPROGRAMS\Rechnungstool"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\Deinstallieren.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "Software\Rechnungstool"
  MessageBox MB_ICONINFORMATION "Das Rechnungstool wurde entfernt.$\r$\n$\r$\nIhre Daten (Kunden, Rechnungen, PDFs) wurden NICHT gelöscht. Sie liegen weiterhin im gewählten Datenordner."
SectionEnd
